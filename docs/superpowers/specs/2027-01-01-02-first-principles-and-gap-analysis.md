# Addendum A — First-Principles Review, Missing Considerations & Validation Gates

- **Date:** 2027-01-01
- **Companion to:** `2027-01-01-00-master-documentation-index.md`, `2027-01-01-coppeliasim-backend-design.md`, `2027-01-01-web-gui-design.md`
- **Method:** first-principles-thinking skill — separate facts/assumptions/inferences/preferences; find the binding constraint; compare real alternatives; define the cheapest decisive test before commitment.

---

## 1. The real objective (challenge the framing)

RoboArm's actual product is a **measurement and diagnosis instrument for image-conditioned manipulation agents**:

1. Run a bounded agent loop (observe RGB-D + structured summary → model → validated action → physics step).
2. Score the outcome with an independent physics oracle.
3. Preserve a complete, replayable evidence trail so a human can determine **why** an episode passed or failed.
4. Compare models/seeds/scenarios under a fixed protocol.

The PyBullet sim, the Coppelia migration, and the web GUI are **means** to that objective. The user's stated reasons for Coppelia — better quality, more arms, more control — are capability investments. The web GUI is an observability and appeal investment. Neither is the current measured bottleneck to task success.

### 1.1 Evidence from the repo's own report (facts)

`docs/MODEL_EVALUATION.md`, run `20261231T070005Z-ae6f4c5c`, 21 episodes, Muse Ember 1.1, seeds 0–2, variation 2 cm, 12-turn cap:

| Terminal cause | Episodes | Layer |
|---|---:|---|
| Model read timeout (20 s × attempts) | 12 | Inference/network |
| DNS lookup failure | 2 | Network/environment |
| IK position error > 2 cm | 3 | Controller/reachability |
| Missed grasp (no contact) | 1 | Grasp/perception |
| **Verified success** | **3** | — |

Supporting telemetry: 106 requests, **47 transport retries**, 85 accepted actions, mean episode 95.3 s.

**Inference:** roughly 14/21 terminal failures are upstream of the simulator; ~4/21 are manipulation/control. Some timeout episodes may have been struggling with the task, but the recorded terminal cause is transport. This is the single most important fact for sequencing.

### 1.2 What this means (inference, labeled)

- Migrating to Coppelia is **unlikely to materially change the 14.3% headline** unless it also improves the IK/reachability/grasp minority of failures and the action contract.
- The migration can still be worth it for: future arm/engine research, better sensor/visual fidelity, demos, and reducing the 3 IK + 1 grasp class.
- The GUI's highest-value job is making the **timeout-vs-control distinction obvious per episode** and shortening the diagnose loop — not looking impressive.
- A separate **reliability workstream** (timeouts, streaming, retries, DNS, possibly a local/mock endpoint for UI dev) has the largest expected impact on measured success and on evaluation throughput.

### 1.3 Separate the three goals (do not let one proxy for another)

| Goal | What improves it | What does not |
|---|---|---|
| Valid measurement | Fixed protocol, oracle integrity, parity, uncertainty reporting | Prettier renderer, more arms |
| Task success rate | Reliable inference, richer action/controller, better grasp/IK, scenario coverage | A dashboard, a new sim alone |
| Appeal / diagnosis speed | Web trace/replay/3D, cinematic export, clear failure taxonomy | More physics engines |

---

## 2. Facts, assumptions, inferences, unknowns

### Facts (verified in repo or local install)
- The failure distribution and metrics above are from the committed report.
- CoppeliaSim Edu 4.10.0 is installed with the ZMQ plugin, all five engines, the native Panda TTM, and client 2.0.4.
- Coppelia 4.10 supports color-coded handle rendering and meter-depth retrieval (local manual + headers).
- The current wrist camera contract changed in PR #4 (320×240, fov 75, new mount).
- Tests patch `harness.TableSim.from_scenario` and `evaluation.TableSim.execute`.

### Assumptions (temporarily treated true)
- The ZMQ function API 2.0.4 can drive scene creation, stepping, vision, joints, and parenting from Python at acceptable latency.
- The native Panda TTM exposes 7 arm + 2 finger joints and a usable hand/EE frame.
- MuJoCo engine in Coppelia behaves well with the weld/position-control setup.
- A single localhost ZMQ connection survives dozens of sequential episodes with explicit cleanup.

### Inferences (derived, not measured)
- Per-episode Coppelia overhead (process + scene build + several API round trips per step/capture) will exceed PyBullet DIRECT; benchmark throughput may drop.
- Coded-handle segmentation removes the need for the 12000 color threshold for identity, but RGB color naming still needs a handle→color map.
- The web 3D viewport will be schematic/reconstructed geometry, not true Coppelia pixels, unless server-side frame streaming is added.

### Unknowns that could change the plan
- Does `sim_rendermode_codedimg=9` work in `-h`/Xvfb on this machine, or only legacy `colorcoded=2` / GUI?
- Exact coded-buffer decode formula and whether packet1 handles suffice for per-pixel masks.
- Whether a weld attachment passes the existing 0.03 m/s post-release gate after the 0.5 s settle under MuJoCo.
- Whether the native Panda's wrist mount frame matches the PR #4 offsets closely enough to reuse camera calibration.
- Edu license interpretation for a public benchmark/report repository (the code/report can be public; the Edu app itself is not committed).

---

## 3. Cross-backend validity: the missing parity layer

The two design docs describe building the Coppelia backend, but the **most important methodological artifact** is a parity harness. Without it, a model-score change after migration is uninterpretable.

### 3.1 Golden action-trace parity test

1. **Freeze a trace on PyBullet.** For each of the 7 scenarios × a few seeds, run the **scripted six-action baseline** (and optionally a recorded model action trace from an artifact `events.jsonl`) and record, after every action and at fixed sub-steps:
   - EE position/quaternion, all joint positions,
   - every object position/quaternion/velocity,
   - contact set, `held` id,
   - camera RGB/depth/seg hashes or downsampled arrays,
   - `ActionResult.accepted/detail` and verification result.
   Store under `tests/fixtures/parity/<scenario>-<seed>.json` (small state) + optional `.npz` (frames), committed if small.
2. **Replay the identical `Action` list on Coppelia** with the same scenario/seed and the same action timing semantics (duration-based `_advance`, not step-count).
3. **Compare with explicit tolerances** (these are *characterization* tolerances, not the task oracle):
   - EE/object XY ≤ e.g. 1–2 cm, Z ≤ 1 cm, quaternion angle ≤ ~10–15° (physics engines differ),
   - same grasp/release stage and final verification boolean on the easy scenario,
   - segmentation handle mapping is internally consistent (not equal ids across backends — compare via object name/color),
   - camera calibration: unprojected table-plane error ≤ a few mm.
4. **Report, don't hide, divergence.** The parity report is a table per scenario: PyBullet vs Coppelia-Bullet vs Coppelia-MuJoCo final distance, grasp success, verify boolean, mean per-action sim time. Divergence is expected; silent divergence is the failure.

### 3.2 Oracle threshold policy

The 2 cm IK bound, 3 cm placement tolerance, 1.5 cm height, and velocity gates were tuned against PyBullet's IK solver and Bullet contacts. Two honest options:

- **Comparability track (recommended first):** keep the exact thresholds and formulas on Coppelia so the *rule* is unchanged; report that the physics engine changed. This answers "what would the same agent score on Coppelia under the same judge?"
- **Fairness track (second):** recalibrate thresholds only with documented justification (e.g., Coppelia IK residual distribution), version them (`oracle_version`), and never mix the two in one leaderboard.

Never relax a threshold mid-campaign to make Coppelia pass. The repo already has a norm of keeping failures visible (README notes edge/height scenarios fail the 2 cm threshold).

### 3.3 Versioning the metric

Add to every manifest/report row: `simulator` (`pybullet|coppeliasim`), `simulator_version` (PyBullet 3.2.7 / Coppelia 4.10.0 rev0), `physics_engine` (Bullet/MuJoCo/ODE/...), `remote_api` (2.0.4), `oracle_version`, `scene_version`, `schema_version`. The first Coppelia seven-scenario run is a **new baseline**, not a delta against the PyBullet 14.3%.

---

## 4. The action/control contract is the real "more control" gap

Coppelia offers 6-DOF IK, OMPL collision-free planning, force/torque sensors, gripper width, and multiple arms. **None of that reaches the model today**, because `roboarm/types.py:Action` only carries `kind`, `x_cm/y_cm/z_cm`, binary `state`, and done fields; `intent.py` validates only those; the prompt teaches only those.

### 4.1 Proposed contract evolution (backward compatible)

Keep the v1 fields working; add optional fields and a new prompt/schema version (`bounded-rgbd-next-action-v3`):

```
Action(kind="move",
       x_cm, y_cm, z_cm,                 # existing target position
       roll_deg=None, pitch_deg=None, yaw_deg=None,  # optional orientation; default = current down pose
       gripper_width=None,               # optional continuous width 0..0.08 m (overrides open/closed)
       speed=None,                       # optional bounded speed factor
       waypoints=None,                   # optional ordered intermediate xyz list
       plan="joint"|"cartesian"|"ompl")  # optional planner hint
```

- The simulator backend maps this to PyBullet (ignore unsupported fields or approximate) and Coppelia (IK target pose / OMPL path / joint targets).
- Add a **feasibility pre-check** before execution (the PRIOR_ART action item): IK reachability + collision/clearance + joint-limit check returns a structured `feasible/reason`; infeasible proposals are rejected *before* stepping and feed the same recovery loop. This directly targets the 3 IK failures and the edge/height reachability cases.
- Expose gripper **width** and contact/force so a grasp isn't only binary; keep binary `open/closed` as the model-facing default.
- Surface richer `ActionResult` diagnostics: `ik_residual_m`, `ik_iterations`, `planned_path_collision`, `contact_count`, `grasp_force_n`, `sim_time_s`.

### 4.2 Why this matters for arm diversity

Different arms have different reach, DOF, grippers, and mount frames. A Cartesian + fixed-down + binary-gripper abstraction hides most differences (good for portability) but also wastes them. The `RobotRig` profile + optional richer action fields let advanced callers use arm-specific capability while the default agent loop stays arm-agnostic. Do not expose raw joint control to the LLM in v1 — that increases action space and failure modes without evidence it helps.

---

## 5. Segmentation/perception: correct the identity source

Even with native coded handles, the current `perception.py` derives color from the median RGB and applies a TinyRenderer-tuned threshold (12000). Under Coppelia's OpenGL3/MuJoCo rendering, lighting and materials shift medians.

**Better design (backend-neutral):** the simulator already knows each object's authoritative `color` and `body_id/handle`. Pass a `handle → {color, name, cm size}` map alongside the frame (in `CameraInfo` or the observation), and have perception:

1. Use the segmentation mask for instance identity (PyBullet low-24-bit body id; Coppelia decoded handle).
2. Assign color/name from the authoritative map, not pixel classification.
3. Keep the RGB-median classifier only as a fallback/validation (and recalibrate its threshold per renderer).

This also fixes a latent issue: color classification is doing identity work that segmentation already solves. Add a `segmentation_scheme` discriminator (`pybullet_body_link` vs `coded_handle` vs `color_key`) so perception can branch without breaking old artifacts.

**YOLO/world-model verdict (recorded):** YOLO supplies boxes/classes and needs a tracker for stable ids; it does not supply metric depth (still need the depth sensor) and adds latency/GPU. It is a reasonable *future* fallback if coded handles fail or for real-camera transfer, not a Phase-1 requirement. A learned "world model" cannot be pip-installed into this loop today and should not block the migration.

---

## 6. Other missing considerations (the "what weren't we thinking about" list)

### 6.1 Sensor realism vs visual quality
If the motivation includes sim-to-real or robust VLA evaluation, prettier rendering is insufficient. Add an explicit **domain randomization / sensor model** layer (opt-in, seeded, recorded):
- camera: Gaussian/shot noise, slight blur, exposure/white-balance jitter, lens distortion, optional vignette, depth noise/dropout;
- scene: light position/intensity/color, table/object material roughness, texture swaps;
- physics: friction, mass, inertia, slight object dimension jitter;
- keep a "clean" profile as the parity/comparison default so randomization doesn't confound the backend comparison.

### 6.2 Task/object diversity
Seven cube-only scenarios cannot showcase diverse arms. Plan a **capability track** (separate from the parity track): non-cube primitives (cylinders, spheres), articulated drawers/doors, tools, containers, stacks, ycb-like meshes, multi-object rearrangement, language paraphrases, and multi-step chains (the PRIOR_ART doc already asks for chains). Do not expand scope during the backend parity migration.

### 6.3 Step-level observability (needed by both diagnosis and the GUI)
Today `_step(count)` runs 60/180/120 physics steps with no callback, so the system is blind during a move. Add an optional **step observer** that samples at a fixed sim-time cadence (e.g., every ~16 ms or every N substeps): EE pose, joint positions, object poses, contacts, sim time. Keep a bounded ring buffer for the live view and optionally persist a compact trajectory per action. This enables: smooth digital-twin animation, mid-motion IK-failure diagnosis, contact/force plots, and truthful replay (current replay only has pre-action keyframes; browser tweening is interpolation, not recorded motion — label it).

### 6.4 Clock and schema
- Use **simulation time + frame_id** as the timeline; wall-clock `captured_at` is metadata only.
- Add `schema_version` to `events.jsonl`, `.npz` sidecars, and state snapshots; readers tolerate missing new fields for old runs (degraded replay).

### 6.5 Coppelia operations and throughput
- Per-episode cost: connect (once per process) + scene build + object/robot handles + ~3 API calls per camera per capture + stepping. Benchmark it; the model call (~seconds) may dominate anyway, but the offline scripted baseline and CI are sim-bound.
- For matrices: one persistent app, rigorous cleanup; if unstable, one dedicated `-h` instance per matrix run with a fixed port; if parallelism is ever needed, allocate a port pool and separate scene namespaces (Edu seat/resource limits apply).
- Add crash detection: if the ZMQ socket drops mid-episode, classify as `simulator_error` (not model failure), restart the app/instance, and preserve the partial artifact.
- Record Coppelia CPU/GPU/render backend and whether vision used OpenGL3 vs legacy vs POV-Ray.

### 6.6 Engine choice nuance
Coppelia ships MuJoCo 3.2.6; standalone MuJoCo is also a free, headless, in-process Python library with excellent contacts. Keep the backend interface engine-agnostic so a future `mujoco_sim.py` is possible. The user picked Coppelia-MuJoCo first; the Coppelia-Bullet control run is essential to distinguish "Coppelia integration effects" from "MuJoCo engine effects."

### 6.7 Cost and safety of the web layer
The web server can trigger **paid** Muse runs and launch/kill local processes. Add: a pre-run cost estimate (`models × scenarios × seeds × max_turns × avg tokens × price`), a hard spend cap, rate limiting on start, explicit paid-model confirmation, and no network bind by default. The LLM key never leaves the server.

### 6.8 Frontend engineering in a Python-only repo
- No JS toolchain exists. Prefer no-build ES modules + vendored Three.js/fonts; add a tiny JSON contract fixture generated from Python and a Playwright smoke (the `webapp-testing`/`browser-testing` skills are available).
- Performance: downsample point clouds (e.g., ≤ 20k points), virtualize frame loading, dispose Three geometries/textures on episode switch, handle `webglcontextlost`, cap pixel ratio at 2.
- Deep links to run/episode/turn/camera so markdown reports can link to a failure.
- Offline: vendor fonts and Three; the only runtime internet dependency should be the existing LLM endpoint.

### 6.9 Accessibility and color
The scene's red/green cubes plus success/failure red/green create a deuteranopia problem. Encode identity with **color + letter/shape + id label**, not color alone; UI status uses icon + text in addition to color; meet contrast; full keyboard operability for the console; `prefers-reduced-motion` disables tweens/particles.

### 6.10 Documentation and knowledge capture
The migration must not live only in code: setup, version pinning, the parity results, engine differences, and the "why additive" decision need docs (see `04-repo-documentation-manifest.md`). Add an ADR so future contributors don't accidentally make Coppelia a hard dependency or delete the PyBullet path.

---

## 7. Alternatives considered at the strategy level

| Option | Mechanism of success | Failure condition | Verdict |
|---|---|---|---|
| Do nothing to sim; fix inference + GUI | Attacks the dominant timeout/DNS failures and diagnosis | Does not satisfy realism/arm goals | **Do anyway as Track R/W0** |
| Coppelia additive (chosen) | More engines/arms/tools + visual quality, zero risk to default suite | Spike fails segmentation/headless/grasp; Edu constraints | Proceed with Phase 0 gate |
| Full Coppelia replacement | One backend, no duplication | Breaks CI/tests/comparability; largest rewrite | Rejected for now |
| MuJoCo standalone backend | Best contacts, free, headless, in-process | No scene editor/built-in robots; more code | Keep interface open; possible third backend |
| Isaac Sim/Lab | Photoreal + GPU parallel RL | Needs RTX, heavy, overkill for tabletop agent eval | Defer |
| Web GUI first on PyBullet | Immediate diagnosis/demo value, no sim risk | Doesn't advance Coppelia goal | Recommended parallel track; user prioritized Coppelia first |

---

## 8. Phase 0 spike: exact checklist, scorecard, and decision gate

**Environment:** use `/home/devansh/CoppeliaSim_Edu_V4_10_0_rev0_Ubuntu22_04/coppeliaSim.sh`; client `coppeliasim-zmqremoteapi-client==2.0.4` in a scratch venv (or the project venv with an optional requirements file). Do not commit spike code unless promoted.

### 8.1 Functional checklist (record exact API calls that work)
1. Launch GUI mode; connect `RemoteAPIClient()` → `require('sim')`; read `sim.getStringParam(sim.stringparam_app_arg1)` or version; enable stepping; start/step/stop.
2. Create a floor + table cuboid + 4 colored cuboids via remote API; set dynamic/respondable/mass/color; set positions matching §3.2.
3. Load `models/robots/non-mobile/FrankaEmikaPanda.ttm`; enumerate joints; confirm 7 revolute arm joints + 2 finger joints and identify hand/EE object path.
4. Create a perspective vision sensor 320×240 fov 60 at the workspace pose; `handleVisionSensor`; `getVisionSensorImg`; `getVisionSensorDepth(h,1)` + `unpackFloatTable`; verify shapes and meter range.
5. Create a second sensor in a coded-handle render mode (`colorcoded=2`, then try `codedimg=9` under GUI and `-h`); decode to per-pixel handles; compare with `readVisionSensor` packet1 and the cuboid handles.
6. Move one arm joint / drive an IK target; step; read EE pose; measure a target move error.
7. Close fingers on a cube; create the recommended weld/force attachment; carry it through a move; release; measure residual linear/angular velocity after 0.5 s.
8. Recreate the wrist sensor mount from PR #4; verify it tracks the hand.
9. Test `-h` headless capture (and `-H` if a display is available via Xvfb); record whether OpenGL3/coded works and capture latency.
10. Disconnect; reconnect; run a second scene; verify no handle/object leakage.

### 8.2 Scorecard (fill with numbers; this becomes the comparison doc seed)

| Capability | Metric | PyBullet ref | Coppelia result | Pass? |
|---|---|---|---|---|
| RGB capture | shape/dtype, ms/frame | 320×240 uint8 | | |
| Depth | meter range vs known plane, ms | camera-Z m | | |
| Segmentation | mask→object accuracy, ms | body-id exact | | |
| Camera calibration | table-plane unproject error (mm) | ~0 | | |
| IK move | EE error cm / iterations / ms | threshold 2 cm | | |
| Grasp | contact→carry success (n=10) | constraint weld | | |
| Release settle | residual m/s, rad/s after 0.5 s | gate 0.03/0.5 | | |
| Episode sim time | scripted 6 actions, s | baseline | | |
| Headless | `-h`/Xvfb capture yes/no | DIRECT yes | | |
| Cleanup | handles after 2 episodes | n/a | | |

### 8.3 Decision rule
- **Proceed to Phase 1** if: coded handles (or a validated color-key) give exact object masks, depth calibrates, one grasp carries and releases within the velocity gate, and cleanup is clean.
- **Proceed with reduced scope** if segmentation must be color-key or headless needs Xvfb — document and continue.
- **Stop/reconsider** if headless vision is unavailable and CI/local automation is a hard requirement, or grasp cannot satisfy the oracle without freezing objects; then evaluate the standalone MuJoCo backend or stay on PyBullet and invest in the GUI/reliability.

---

## 9. What evidence would change this recommendation

- If the Phase-0 scorecard shows Coppelia-MuJoCo materially reduces IK/grasp failures on the scripted baseline (e.g., grasp 10/10 and all reachable scenarios within 2 cm) with acceptable throughput, accelerate Phase 2 and the arm-expansion track.
- If transport timeouts are fixed and the failure distribution shifts to control/perception, the sim/action-contract work rises in priority.
- If the user's real goal is a shareable demo rather than evaluation rigor, prioritize the web GUI + cinematic export over deep Coppelia parity.
- If commercial use is intended, resolve Pro licensing before building on Edu-only assets.
