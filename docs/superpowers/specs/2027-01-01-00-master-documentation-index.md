# RoboArm × CoppeliaSim × Web GUI — Master Plan & Documentation Index

- **Date:** 2027-01-01
- **Status:** Draft design set committed for review (2027-01-01) — decisions locked by user where noted; implementation not yet started.
- **Scope:** (1) additive PyBullet → CoppeliaSim backend migration assessment & design; (2) future web GUI ("mview" = generic Three.js viewport); (3) first-principles gap analysis; (4) UX/visual direction; (5) the complete documentation set to produce in-repo.
- **Repository:** `/home/devansh/Code/robo-arm`; technical facts in this set were captured at `326e487` ("Remount wrist camera beside hand along approach axis (#4)").

> **⚠️ Post-draft drift (re-check before implementation):** by commit time local `master` had advanced to **`06ec9e1`** (PRs **#5–#10** and **#65** merged on top of `326e487`). Verified still current: the PR #4 wrist-camera constants in `roboarm/sim.py` (320×240, fov 75, mount `(0.05,0,-0.105)`). Changed/expanded: `harness.py` grew substantially (per-run artifact logging #7; timeout/retry recalibration #8; wrist-angle control #5), CI/coverage (#9), and `docs/audits/2027-01-01/` + `docs/HARNESS_ASSESSMENT.md` landed via #65. The #65 audit filed 4 BLOCKING issues that intersect this plan and must be reconciled before/with Phase 1: **#16** orphaned first grasp constraint on second close + false "released"; **#17** grasp accepts any robot-link contact / first touching object; **#30** done-claims scored against the undisclosed `(54,8)±3 cm` goal (prompt/goal contract); **#49** termination classifier mislabels exhausted HTTP/DNS/budget as `inference_timeout`. Also reconcile with audit themes: close-approach perception collapse (#18), wrist view not fed to structured perception, diagnostic truthfulness (#25), and benchmark honesty (#49–#52). The web failure taxonomy and Coppelia grasp/oracle designs should reference these issue numbers rather than duplicate them. Audit issue tracker referenced by the audit: `architgore050/robo-arm`; configured git `origin` is `devansh1012007/robo-arm` — confirm PR base/upstream before opening the PR.
- **How to use this set:** Read this index first. The two numbered specs are the technical designs; the two addenda capture the later first-principles review, UX vision, and the exact in-repo documentation manifest. Every claim about CoppeliaSim 4.10 was verified against the local install and its bundled manual/headers on 2027-01-01.

---

## 1. One-paragraph program

RoboArm is a software-only PyBullet manipulation harness: a Franka Panda sorts colored cubes while an image-conditioned LLM returns bounded `move`/`gripper`/`done` actions, and an independent physics oracle verifies placement. The user wants to add **CoppeliaSim** for better simulation quality, more robot arms, and more control, and later add a **web GUI with a 3D viewport** for observability, replay, comparison, and demo appeal. The chosen migration strategy is **side-by-side additive**: keep PyBullet as the default, tested backend; add `roboarm/coppelia_sim.py` behind a default-preserving seam; compare backends on the same seven scenarios before any default switch. The web GUI is a separate, later project whose **read-only replay + agent-trace** core can be built on existing artifacts without Coppelia.

**First-principles caveat (see `02-first-principles-and-gap-analysis.md`):** the published 3/21 (14.3%) result was dominated by model/network failures (12 read timeouts + 2 DNS) versus only ~4 control failures (3 IK > 2 cm + 1 missed grasp). Neither Coppelia nor a GUI fixes inference reliability. Treat the sim migration as a **capability/realism investment**, the GUI as a **diagnosis/appeal investment**, and keep a separate workstream for inference reliability.

---

## 2. Documentation set map (in the Plan directory)

| File | Purpose | Status |
|---|---|---|
| `2027-01-01-00-master-documentation-index.md` | This file: entry point, decisions, issue register, roadmap, handoff | v1 |
| `2027-01-01-coppeliasim-backend-design.md` | Full Coppelia additive backend technical spec (interface, lifecycle, cameras, segmentation, grasp, tests, phases) | v2.1 |
| `2027-01-01-web-gui-design.md` | Full web GUI technical spec (architecture, WS/REST protocol, replay, security, phases) | v2.1 |
| `2027-01-01-02-first-principles-and-gap-analysis.md` | Reframe, evidence, all missing considerations, parity/scorecard gates, action-contract gap, ops | v1 |
| `2027-01-01-03-ux-visual-design-and-features.md` | Visual design system, screen specs, 15 features, MCP/21st/Inspo references, motion/a11y | v1 |
| `2027-01-01-04-repo-documentation-manifest.md` | Exact outlines/content for every doc to create/update **inside the repo** during implementation | v1 |

This set lives in `docs/superpowers/specs/2027-01-01-*.md`; during implementation execute the repository documentation manifest in `2027-01-01-04-repo-documentation-manifest.md`.

---

## 3. Current-system facts (verified against code at `326e487`)

### 3.1 Modules and PyBullet surface
- `roboarm/sim.py` — `TableSim`: PyBullet DIRECT/GUI, plane + table + Panda URDF from `pybullet_data`, colored box objects, IK, position control, contact + fixed-constraint grasp, stepping, link/body state.
- `roboarm/camera.py` — `BulletCamera`: one `getCameraImage` call returns RGBA + z-buffer + segmentation (`ER_TINY_RENDERER`, `ER_SEGMENTATION_MASK_OBJECT_AND_LINKINDEX`); builds column-major OpenGL view/projection matrices; converts z-buffer to camera-Z metres.
- `roboarm/perception.py` — unprojects depth with `inverse(projection @ view)`; instance id = `seg & ((1<<24)-1)`; classifies color by median RGB vs `COLORS` (threshold squared distance 12000); emits `ObjectEstimate(object_id="body-<id>", segmentation_id=<id>, ...)`.
- `roboarm/verification.py` — `verify_placement(sim, object_id, goal_xy_cm, tolerance_cm=3, height_tolerance_cm=1.5, max_linear_speed_m_s=0.03, max_angular_speed_rad_s=0.5)` reads `sim.p.getBasePositionAndOrientation/getBaseVelocity`, `sim.held`, `sim._grasp_constraint`.
- `roboarm/scenarios.py` — 7 deterministic scenarios, seeded jitter 0–6 cm, fixed goal `(54, 8)`; `evaluate_placement` reads `sim.p`.
- `roboarm/harness.py` — `run_episode(...)` owns sim create/close, perception → model → action → verify loop; callbacks `on_observation/on_request/on_action_result`; prints backend; completion id check `body-{target.body_id}`.
- `roboarm/evaluation.py` — offline six-action scripted baseline; `evaluate_scenario(...)` hardcodes `TableSim.from_scenario`; `sim.held is target` identity check.
- `roboarm/cli.py` — flags `--gui --max-turns --scenario --seed --variation-cm --model --evaluate-catalog --max-tasks`.
- `roboarm/intent.py` — OpenAI-compatible chat/completions to OpenCode Go; PNG encoder; action schema/validation; prompt `bounded-rgbd-next-action-v2`; tells the model segmentation ids are "PyBullet body IDs".
- `benchmarks/live_evaluation.py` — paired matrix runner + `EpisodeArtifacts`; writes `events.jsonl` (4 event kinds), per-turn `.npz` + `.json`, `manifest.json`, `result.json`, `summary.json`; records `pybullet` version.
- `benchmarks/evaluation.py`, `benchmarks/smoke.py`, `benchmarks/adapters.py`, `benchmarks/converted/*` — repeated-seed reporting, camera/adapter smoke, benchmark shims.
- Tests: `tests/test_simulation.py`, `test_safety_verification.py` use a real `TableSim`; `test_cli_live.py` patches `harness.TableSim.from_scenario`; `test_evaluation_suite.py` patches `roboarm.evaluation.TableSim.execute`. **These patch targets must keep working.**

### 3.2 Hardcoded physical contract (replicate or explicitly version)
- `table_z = 0.625` m; table half-extents `(0.30,0.30,0.025)`, center `(0.45, 0, 0.600)` → top z 0.625, spans x `[0.15,0.75]`, y `[-0.30,0.30]`.
- Robot base `(0, -0.40, 0.625)`; Panda `ee_link=11`, arm joints `[0..6]`, fingers `[9,10]`; initial q `[0,-0.5,0,-2.3,0,1.8,0.8]`.
- Object spawn `(0.15+x/100, -0.30+y/100, 0.625+h/200)`; workspace origin world `(0.15,-0.30)`; bounds x,y 0–60 cm, z 0–30 cm.
- Move target `(0.15+x/100, -0.30+y/100, 0.625+z/100-0.02)`, EE down orientation Euler `(π,0,0)`; move 180 steps, gripper 120, reset 60; dt 1/240; solver iterations 100; gravity -9.81.
- Move acceptance EE error ≤ 0.02 m. Grasp: contact → `JOINT_FIXED` constraint maxForce 100.
- Cameras at HEAD `326e487`:
  - Workspace 320×240, fov 60°, near 0.05, far 2.0, eye `(0.45,0,1.45)`, target `(0.45,0,0.625)`.
  - Wrist `auxiliary_0`: **320×240, fov 75°**, near 0.015, far 0.8; live mount eye local `(0.05,0,-0.105)`, target local `(0.05,0,0.095)`, up local `(1,0,0)` (PR #4; earlier docs that say 160×120/fov78/`(0.045,0,-0.12)` are stale).

### 3.3 Published evaluation baseline (2026-12-31 run `20261231T070005Z-ae6f4c5c`)
- Muse Ember 1.1, RGB + sensor summary, seeds 0–2, variation 2 cm, 12-turn cap: **3/21 = 14.3%**, Wilson 95% 5.0–34.6%.
- 106 requests, 47 retries, 85 accepted actions, mean episode 95.3 s.
- Terminal failure causes recorded: **12 model read timeouts, 2 DNS lookup failures, 3 IK errors > 2 cm, 1 missed grasp**; 3 passed the oracle.
- Per-scenario successes: two_object_sort 1/3; four_object_clutter 0/3; tall_and_short 1/3; occluded_pair 0/3; edge_to_edge 0/3; dense_cluster 0/3; height_variety 1/3.

### 3.4 Verified CoppeliaSim environment (this machine)
- Install: `/home/devansh/CoppeliaSim_Edu_V4_10_0_rev0_Ubuntu22_04`; launcher `coppeliaSim.sh`; **Edu 4.10.0 rev0**.
- Plugins/libs present: ZMQ remote API (`libsimZMQ`), URDF (`libsimURDF`), OpenGL3 (`libsimOpenGL3`), POV-Ray (`libsimPovRay`), Bullet 2.78/2.83, ODE, **MuJoCo 3.2.6** (`libmujoco.so.3.2.6`, `libsimMujoco`), Newton, Vortex, IK (`libsimIK`), OMPL, ROS2, glTF, SDF, Python.
- Native robot asset: `models/robots/non-mobile/FrankaEmikaPanda.ttm`.
- Python client bundled: `programming/zmqRemoteApi/clients/python` → `coppeliasim_zmqremoteapi_client` **2.0.4**; `pyproject.toml` deps `pyzmq` + **`cbor`** (not `cbor2`), requires-python ≥3.8. PyPI latest also 2.0.4. Default endpoint `localhost:23000`.
- New OOP client `coppeliasim-python` (4.11.x line, 2026-12) targets zmqRemoteApi-2 and may need a newer app — **not for Phase 1**.
- Vision API (4.10 local manual): `sim.getVisionSensorImg(h)`; `sim.getVisionSensorDepth(h, options=0)` returns bytes, **bit0=1 → metres**, decode with `sim.unpackFloatTable`; requires prior `sim.handleVisionSensor`. Render modes in `programming/include/simLib/simConst.h`: `opengl=0, colorcoded=2, povray=3, opengl3=6, oglimg=8, codedimg=9`. Manual states color-coded-handles mode codes handles into pixels and `readVisionSensor` packet1 returns detected handles (round down).
- Headless CLI: `-h` emulated headless (suppress windows); `-H` true headless via `libcoppeliaSimHeadless` (manual still notes a display server may be required); `-s<ms>` auto-run duration; `-q` quit after first run; scene/model positional arg.
- At review time no Coppelia process was running and port 23000 was closed.

---

## 4. Locked decisions (user-confirmed 2027-01-01)

| # | Decision | Choice |
|---|---|---|
| D1 | Migration strategy | **Side-by-side additive**; keep PyBullet default and all current tests/patch targets working |
| D2 | First implementation target | **Coppelia Phase 0 spike → Phase 1 module** (web GUI follows; read-only web replay may proceed in parallel as a diagnostic but is not the critical path) |
| D3 | Coppelia license | **Edu local research is acceptable**; commit no Coppelia binaries or Edu-authored binary `.ttt`; no public CI; obtain Pro before any commercial/redistributed use |
| D4 | "mview" meaning | A **generic interactive Three.js viewport** (not Google `<model-viewer>`, not a mandated external MView) |
| D5 | Shared-code changes | **Approved** additive, default-preserving seams (`sim_factory`, `CameraInfo.segmentation_scheme`, later harness state hooks); preserve `harness.TableSim` / `evaluation.TableSim` globals |
| D6 | First Coppelia physics engine | **MuJoCo 3.2.6** primary track; also run a **Coppelia-Bullet control** in Phase 2 to separate simulator vs engine effects |
| D7 | Python remote client | Pin `coppeliasim-zmqremoteapi-client==2.0.4` (matches installed 4.10; dependency `cbor`) |
| D8 | Scene/robot source | Phase 0 compares native `FrankaEmikaPanda.ttm` vs PyBullet-URDF import; prefer native TTM if 7+2 joints and clean hand/EE frame; PyBullet URDF is the kinematic/wrist-mount reference |
| D9 | Phase-1 verification | V1 `_PyBulletShim` so `verification.py`/`scenarios.py` stay unmodified; neutral `read_state()`/V2 refactor in Phase 2 (shared with web GUI) |
| D10 | Grasp mechanism | Weld/force-sensor attachment while object stays dynamic; **no velocity zeroing/freezing**; keep the 0.5 s settle; never relax oracle thresholds to force a pass |
| D11 | Episode lifecycle | Dedicated automation scene/instance; track every created handle; per-episode cleanup; fallback to auto-launched dedicated `-h` process per matrix run if leakage appears; never kill a user-launched GUI |
| D12 | Web stack | No-build vanilla ES modules + **locally vendored pinned Three.js + fonts**; FastAPI + uvicorn; reassess React/Vite/R3F only if the comparison dashboard lands in v1 |
| D13 | Web session cardinality | One active live episode per server process (second start → 409); unlimited read-only replay |
| D14 | Web security | Loopback bind; Host/WS-Origin checks; optional `ROBOARM_WEB_TOKEN`; non-loopback requires token; one safe-join helper for all artifact routes; LLM key stays server-side |

Builder-call defaults (correct only if wrong): persistent Coppelia app + handle cleanup rather than per-episode process; native coded-handle segmentation primary with color-key fallback; web GUI W0–W2 read-only first; separate `artifacts/gui-sessions/` root for interactive runs.

---

## 5. Complete issue register (everything raised across the engagement)

Legend: **P0** = Phase 0 spike resolves; **P1** = Phase 1 module; **P2** = wiring/parity; **W** = web GUI track; **OPS** = docs/CI/license.

| # | Area | Issue / requirement | Phase | Detail doc |
|---|---|---|---|---|
| I1 | Process model | PyBullet in-process vs Coppelia external app + socket; connection/port lifecycle | P0/P1 | coppelia spec §7.2 |
| I2 | Synchronization | Enable stepping mode + `sim.step()` trigger to preserve capture→act→step | P1 | coppelia §7.6 |
| I3 | Scene construction | Code-built scene vs `.ttt`/API; re-apply seeded jitter per reset | P1 | coppelia §7.4 |
| I4 | Episode lifecycle | Per-episode handle cleanup in a persistent app; no leaked cuboids/sensors across dozens of matrix episodes; reset() | P1/P2 | coppelia §7.2; gap doc §6 |
| I5 | Robot identity | No shared joint indices; per-robot `RobotRig` name→handle map; native TTM vs URDF frames | P0/P1 | coppelia §7.5 |
| I6 | IK/control | `calculateInverseKinematics` vs scene IK group/`simIK`; 2 cm bound & force/velocity params not 1:1 | P1/P2 | coppelia §7.6; gap doc §4 |
| I7 | Grasp/contact | Fixed constraint vs weld/force attachment; parenting resets hierarchy; preserve dynamic object + velocity gate | P1 | coppelia §7.7 |
| I8 | Segmentation | Native coded handles (primary) vs color-key fallback vs YOLO/tracker; preserve `body-<handle>` | P0/P1 | coppelia §7.8; gap doc §5 |
| I9 | Camera/depth/matrices | Separate RGB/depth calls; meter-depth bit; row flip; background depth→far; column-major OpenGL matrices | P0/P1 | coppelia §7.8 |
| I10 | Verification oracle | Shim the two `sim.p` calls or neutral state interface; preserve `held is target` identity and `_grasp_constraint` sentinel | P1/P2 | coppelia §7.9 |
| I11 | Determinism | Network/engine nondeterminism; fixed dt + stepping + seeded jitter; no cross-engine bit parity | P1/P2 | coppelia §7.14 |
| I12 | Headless/CI | `-h/-H` display caveat; POV-Ray slow; Xvfb/OpenGL3 recipe; skip guard does a real capture | P0/OPS | coppelia §7.13; manifest runbook |
| I13 | Packaging | Optional `requirements-coppelia.txt`; app install/version; client dep `cbor`; keep pybullet in main requirements | P1/OPS | coppelia §7.12 |
| I14 | Licensing | Edu education-only; no committed binaries/Edu `.ttt`; no public CI; Pro for commercial | OPS | gap doc §8; setup doc outline |
| I15 | Reporting | Record backend, app/client/engine/render-mode versions + `schema_version` in manifest/reports | P2/W | coppelia §7.11; web §5 |
| I16 | YOLO/world-model | Not a drop-in: boxes/classes + tracker IDs, no depth, latency; optional future fallback only | — | gap doc §5 |
| I17 | Localhost networking | Removes WAN issues, not socket RTT, lifecycle, stepping, process supervision | P1/W | gap doc §7 |
| I18 | Frontend/display | No web UI today; Coppelia GUI is the native debugger; browser GUI is separate and needs state hooks | W | web spec; UX doc |
| I19 | Test patch targets | Keep `harness.TableSim` & `evaluation.TableSim` globals; additive `sim_factory` | P1 | coppelia §7.10 |
| I20 | Cross-backend validity | Golden action-trace parity test; threshold policy; new baseline labeling | P2 | gap doc §3 |
| I21 | Action contract ceiling | Fixed-down 3-DOF action hides Coppelia control; add 6D pose/gripper width/waypoints/feasibility | P2+ | gap doc §4 |
| I22 | Sensor realism | Prettier ≠ valid; optional noise/distortion/lighting/material/friction domain randomization | P2+ | gap doc §6 |
| I23 | Task/object diversity | Cubes-only limits arm diversity payoff; parity track vs capability track | P3 | gap doc §6 |
| I24 | Inference reliability | 14/21 terminal failures are timeout/DNS; separate workstream (timeouts/streaming/retries) | independent | gap doc §2 |
| I25 | Web data architecture | Event-sourced `events.jsonl` as single source for live WS + replay; schema version | W0/W1 | UX doc §7; web §9 |
| I26 | Step telemetry | Blind 180/120-step loops; add step observer for smooth twin + mid-motion diagnosis; sim-time clock | P2/W0 | UX doc §7 |
| I27 | Web security/cost | Drive-by localhost requests, WS Origin, paid-run budget guard, safe artifact paths | W | web §12; UX §9 |
| I28 | Frontend quality | Contract fixtures, Playwright smoke, point-cloud downsample, npz virtualization, WebGL context loss, offline fonts/Three, deep links, a11y/reduced-motion | W | UX doc §8–10 |

---

## 6. Target architecture (after implementation)

```
                         ┌──────────────────────────────┐
   CLI / benchmarks ───► │ roboarm.harness.run_episode   │
                         │  (backend factory, callbacks) │
                         └───────┬───────────────┬──────┘
                                 │               │
              ┌──────────────────▼──┐      ┌─────▼──────────────────┐
              │ PyBulletBackend     │      │ CoppeliaTableSim        │
              │ (existing TableSim) │      │ ZMQ 2.0.4 → app 4.10    │
              │ default; CI tested  │      │ MuJoCo/Bullet engines   │
              └──────────┬──────────┘      └──────────┬──────────────┘
                         │  common surface: from_scenario/capture/execute/
                         │  close/read_state + p-shim (Coppelia Phase 1)
                         └───────────────┬─────────────┘
                                         ▼
                         CameraFrame / Observation / ActionResult / SimState
                                         │
              ┌──────────────────────────┴───────────────────────────┐
              │ Event-sourced run log: events.jsonl + *.npz + state   │
              └───────────────┬───────────────────────┬───────────────┘
                              │ tail (WS)             │ read (replay)
                              ▼                       ▼
                   FastAPI web server  ──────►  Three.js Mission Control
                   (sessions, artifacts,        (viewport, cameras, X-ray,
                    safe paths, token)           trace, timeline, compare)
```

The model layer (`settings.py`, `intent.py`, HTTP retries, modality policy) and scenarios stay simulator-agnostic.

---

## 7. Roadmap with decision gates

### Track C — Coppelia (user priority)
- **Phase 0 — Spike (throwaway, no tests required).** Exact checklist and scorecard in `02-first-principles-and-gap-analysis.md` §8. **Go/No-Go gate:** coded handles decode to cuboid handles; meter depth + row alignment pass calibration; one weld grasp carries a cube through a move and releases; capture latency acceptable; headless path documented. If segmentation or headless vision fails after time-box, fall back to color-key and/or GUI-mode and re-scope.
- **Phase 1 — Additive module.** `roboarm/coppelia_sim.py`, `requirements-coppelia.txt`, `benchmarks/coppelia_smoke.py`, additive seam + `CameraInfo.segmentation_scheme`/perception branch, `tests/test_coppelia_sim.py` (skip unless reachable + real capture health check). Acceptance: real `evaluate_scenario("two_object_sort", seed=0, sim_factory=CoppeliaTableSim)` runs six actions; either verifies or documents the exact failing stage with unchanged thresholds; no handle leakage across two episodes; existing suite green.
- **Phase 2 — Wire-in + parity.** Backend factory/settings/CLI flag; evaluation + live-matrix threading; manifest versions; neutral `read_state()` + V2 verification; golden-trace parity; seven-scenario × seeds on Coppelia-MuJoCo **and** Coppelia-Bullet control; write `docs/SIM_BACKEND_COMPARISON.md`.
- **Phase 3 — Hardening/capability.** Setup doc, leak/port tests, optional auto-launch + git-ignored template `.ttt`, Xvfb recipe, performance pass, domain randomization, richer action contract, task/object expansion.

### Track W — Web GUI (after Coppelia Phase 1, or read-only core in parallel)
- **W0 Contract + hooks:** `SimState`/`read_state` (PyBullet first), additive `on_state`/`RunControl`, event-schema version, `web_protocol.py`, FastAPI skeleton, Python contract tests.
- **W1 Read-only live viewer:** vendored Three.js scene, camera panels, action feed, Start/Stop for PyBullet.
- **W2 Replay + timeline:** run indexing, npz frame endpoints + cache, degraded replay for old runs, turn scrubber, artifact gallery.
- **W3 Interaction:** picking/inspector, frustums, presets, goal/tolerance overlays, trails, pause/step/manual action, backend/model selectors, budget guard.
- **W4 Dashboard/extras:** paired compare, heatmaps/Wilson, failure taxonomy, model inspector, cinematic export, prompt lab, scenario studio, optional React migration, subprocess isolation.

### Track R — Reliability (independent, likely biggest score lever)
- Separate workstream for the 12 timeouts/2 DNS: longer/streaming requests, connect/read timeout split, retry budget vs action budget, DNS resilience, optional local/mock model for UI development. Do not attribute its gains to the sim migration.

---

## 8. Master acceptance checklist

**Coppelia Phase 1**
- [ ] `.venv` with `coppeliasim-zmqremoteapi-client==2.0.4` connects to launched 4.10 app on 23000.
- [ ] `benchmarks/coppelia_smoke.py` prints correct RGB/depth/seg shapes and decoded handles.
- [ ] Camera calibration: unprojected table plane + cube centers within tolerance; depth is planar camera-Z metres; channels pixel-aligned.
- [ ] Coded-handle mask ids equal `SimObject.body_id`; `body-<id>` completion checks work.
- [ ] Scripted six-action baseline runs through the **real** `evaluate_scenario`; result or honest failure recorded; thresholds unchanged.
- [ ] Grasp weld carries object; release restores dynamics; verification's released/on-table/stationary gates evaluated honestly.
- [ ] Two sequential episodes leave zero leaked handles/objects/sensors.
- [ ] `python -m unittest discover -s tests -v` passes with no Coppelia running (including patched tests).
- [ ] No secrets, `.env`, `artifacts/`, Coppelia binaries, or Edu `.ttt` committed.

**Web GUI**
- [ ] `python -m roboarm.web` (or documented module) serves same-origin app; no CDN runtime dependency.
- [ ] Live PyBullet episode streams state + frames; Stop works at turn/action boundary; paid-run guard active.
- [ ] Replay works from existing artifacts (degraded robot) and new state-rich runs (full rig).
- [ ] All artifact routes confined to configured roots; WS/Host checks reject cross-origin; token enforced when set/non-loopback.
- [ ] Keyboard-only core flows; reduced-motion respected; color not sole encoding; Playwright smoke + contract fixture pass.

**Documentation**
- [ ] Every file in `04-repo-documentation-manifest.md` created/updated with commands verified against this checkout.
- [ ] Reports label simulator/engine/version and input modality (AGENTS.md rule).

---

## 9. Top risks (see addenda for mitigations)

1. Segmentation decode / headless OpenGL3 on the installed build (Phase 0 resolves).
2. Grasp stability and post-release velocity gate under MuJoCo.
3. Per-episode scene leakage / process management across long matrices.
4. Cross-backend metric incomparability if thresholds/scenes drift.
5. Scope creep into a full dashboard before the read-only diagnostic core ships.
6. Edu licensing / no public CI / headless display.
7. Inference timeouts remain the dominant failure regardless of sim work.
8. Web GUI cost/security (paid model triggers, localhost drive-by) and frontend maintenance in a Python-only repo.

---

## 10. Handoff to the implementation agent

1. Read this index, then the two specs and two addenda in full.
2. Respect `AGENTS.md`: Python 3.12, 4-space indent, snake_case, `unittest`, headless PyBullet DIRECT for the default suite, no secrets/artifacts/upstream checkouts in commits, keep model defaults in `roboarm/settings.py`, VLA runs require RGB and label modality.
3. First action is the **Phase 0 throwaway spike** (no repo commits required) using the exact install path and client in §3.4; record results in `docs/SIM_BACKEND_COMPARISON.md` draft.
4. Then implement Phase 1 behind the additive seam; run the full unittest suite before claiming completion (evidence before assertions).
5. When entering web work, follow the event-sourcing/state-hook design in the committed web spec + UX addendum, and use the 21st concept board + references as visual direction (structure/behavior, not copied branding).
6. Copy the documentation manifest outputs into the repo in the same PR sequence as the code they describe.
