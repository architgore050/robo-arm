# Addendum C — Repository Documentation Manifest & Detailed Outlines

- **Date:** 2027-01-01
- **Purpose:** Ensure the Coppelia migration and web GUI are **documented in the repository**. This is the content spec an implementation agent follows.
- **Constraint:** These outlines are planning specs in `docs/superpowers/specs/`; during implementation create/update the listed operational docs under `docs/` in the same PR sequence as the code.
- **House style (from `AGENTS.md` + existing docs):** concise, command-first, Python 3.12, 4-space code context, no secrets, label input modality and simulator/engine/version in every report, keep `.env`/`artifacts/`/upstream checkouts out of git, and do not imply real-robot control.

---

## 0. Documentation principles for this repo

1. **One source of truth per fact:** physical constants live in code (`sim.py`/`settings.py`); docs reference them and explain, never duplicate a value that can drift without a "verified at commit" note.
2. **Every run/report records:** git commit, simulator + version, physics engine, remote API/client version, oracle/schema/scene version, model id + input modality, seed, variation.
3. **Commands must be runnable** from repo root with `.venv/bin/python ...`; verify before writing "verified".
4. **Separate claims from measurements:** label screening runs (n=3), confidence intervals, and what was/wasn't tested.
5. **No secrets in docs or examples** beyond the placeholder `your-api-key-here`.
6. **Keep the software-only scope:** no real-robot or sensor-grade claims; Coppelia remains simulation.
7. **Update docs in the same change as the code** that changes the contract (CLI flags, settings, artifact schema, camera intrinsics).

---

## 1. Files to create

### 1.1 `docs/superpowers/specs/2027-01-01-coppeliasim-backend-design.md`
Copy of plan file `2027-01-01-coppeliasim-backend-design.md` (v2.1) **plus** the v3 additions from `2027-01-01-02-first-principles-and-gap-analysis.md` §3–§8 (parity, thresholds, action contract, realism, ops, spike scorecard). Sections:
1. Intent, why, goals/non-goals/anti-goals.
2. Current PyBullet contract (coordinates, rig, stepping, grasp, cameras, perception, oracle, test patch targets) — cite `roboarm/sim.py` etc. at the landed commit.
3. Verified Coppelia environment (install path, 4.10.0 rev0, engines, client 2.0.4/`cbor`, ports, vision/headless facts).
4. Issue register I1–I28 (condensed table).
5. Approaches A/B/C and the selected additive strategy + locked decisions.
6. Backend design: module/class surface, connection/lifecycle/cleanup, scene bootstrap, `RobotRig`, motion/IK, weld grasp, cameras/depth/segmentation, `_PyBulletShim`, `read_state`.
7. Additive seams: `sim_factory`, `CameraInfo.segmentation_scheme`, perception branch, preserving module globals.
8. Parity & oracle policy; version fields.
9. Phased plan 0–3 with acceptance criteria and the Phase-0 scorecard.
10. Risks, licensing, alternatives (MuJoCo/Isaac/Webots/Gazebo/Genesis/Drake).
11. Open decisions resolved + any remaining.

### 1.2 `docs/superpowers/specs/2027-01-01-web-gui-design.md`
Copy of `2027-01-01-web-gui-design.md` (v2.1) **plus** `2027-01-01-03-ux-visual-design-and-features.md` (visual system, screens, features, references). Sections:
1. Intent/audience/jobs; mview = Three.js decision.
2. Goals/non-goals; relationship to Coppelia track and the read-only-first sequencing.
3. Current data sources (callbacks, artifact schema, npz keys, camera contract at PR #4).
4. Required harness hooks: `SimState`/`read_state`, `on_state`, `RunControl`, step observer, sim-time clock, schema version.
5. Architecture: FastAPI + worker thread + queue; event-sourced log tail/replay; directory layout.
6. REST + WebSocket protocol with the exact JSON schemas (state snapshot, start/stop/manual, replay).
7. Artifact readers, safe-join path confinement, frame rendering/caching, npz virtualization.
8. Frontend: no-build ES modules + vendored Three/fonts; design tokens; layout; screens (Mission Control, Replay, Compare, Gallery, Prompt Lab, Scenario Studio, Settings).
9. The 15 features + wow list with phase mapping.
10. Replay rich-vs-degraded behavior and old-artifact compatibility.
11. Security: loopback, Host/Origin, token, paid-run guard, cost estimate, safe paths.
12. Performance, accessibility, responsive, reduced-motion, i18n-ready copy.
13. Testing: contract fixture, Python tests, Playwright smoke, `21st check`.
14. Phases W0–W4, risks, references (21st/Inspo links + concept board).

### 1.3 `docs/COPPELIASIM_SETUP.md` (new — operator runbook)
Detailed outline:
- **What this backend is / is not:** additive optional backend; PyBullet remains default; software-only simulation.
- **Version matrix (verified 2027-01-01):** CoppeliaSim Edu 4.10.0 rev0 Ubuntu22_04 path; ZMQ plugin; Python client 2.0.4; `cbor`; default port 23000; MuJoCo 3.2.6 bundled.
- **Install CoppeliaSim:** download Edu/Pro, unpack, optional symlink `~/CoppeliaSim`; note the machine already has it at the versioned path; first-launch GUI acceptance of license; verify `libsimZMQ.so` present.
- **Install Python client:** `.venv/bin/pip install -r requirements-coppelia.txt`; explain `cbor` vs `cbor2`; verify `python -c "from coppeliasim_zmqremoteapi_client import RemoteAPIClient"`.
- **Start the app:**
  - GUI: `~/CoppeliaSim_Edu_V4_10_0_rev0_Ubuntu22_04/coppeliaSim.sh`
  - emulated headless: `./coppeliaSim.sh -h`
  - true headless: `./coppeliaSim.sh -H` (display caveat; Xvfb recipe)
  - auto-run/quit flags `-s<ms> -q`; how the backend auto-launch (Phase 3) invokes it.
- **Enable/check ZeroMQ remote API:** default port 23000; `remoteApiConnections.txt`; allow localhost; firewall note.
- **Verify install:** run `python -m benchmarks.coppelia_smoke`; expected output shapes/handles; the health-check does a real RGB+depth+coded capture.
- **Select engine:** GUI scene → dynamics engine (MuJoCo/Bullet/ODE/Newton/Vortex); how `COPPELIA_PHYSICS_ENGINE` is recorded; note engine is scene-level in 4.10.
- **Headless CI/Xvfb recipe:** `xvfb-run -a ./coppeliaSim.sh -h`; OpenGL3 vs legacy coded mode; POV-Ray warning; why Coppelia tests are not in the default public CI yet.
- **Troubleshooting table:** connection refused (app not started / port), client/server version mismatch (pin 2.0.4 vs OOP 4.11), black images (render mode/display), depth all 1.0 (options bit), coded image not decoding (use legacy `colorcoded=2`), object leakage (reset/cleanup), slow capture (POV-Ray → OpenGL3), Edu license dialog.
- **Licensing:** Edu education-only; no committed binaries or Edu-authored `.ttt`; Pro for commercial; core GPL note; Franka asset attribution.
- **Uninstall / cleanup:** remove venv extra, no repo state; kill only self-launched processes.

### 1.4 `docs/SIM_BACKEND_COMPARISON.md` (new — parity & results)
Detailed outline:
- **Purpose & non-claims:** engineering parity, not a leaderboard; cross-engine numbers are a new baseline.
- **Methodology:** golden action-trace replay; scenarios/seeds; identical `Action` lists; duration-based stepping; what is compared (EE/object pose, grasp stage, verify boolean, camera calibration, timing).
- **Tolerances table:** pose/quaternion/calibration tolerances (characterization, distinct from task oracle).
- **Threshold policy:** comparability track (same thresholds) vs fairness track (recalibrated, versioned); never mix.
- **Environment/version table:** PyBullet 3.2.7 vs Coppelia 4.10.0 + MuJoCo 3.2.6 vs Coppelia-Bullet; client; render mode; hardware.
- **Phase-0 scorecard** (the §8.2 table from addendum A, filled during spike).
- **Parity results table:** per scenario × backend: final XY distance, grasp, release, verify, sim seconds, notes.
- **Seven-scenario catalog results** on Coppelia-MuJoCo and Coppelia-Bullet (scripted baseline and, later, model runs) with denominators and Wilson intervals; label screening seeds.
- **Known differences:** IK solver, contact/grasp weld, renderer/color, depth convention, joint/frame names, timing.
- **How to reproduce:** exact commands for `benchmarks.evaluation` with `--sim-backend`, parity test, and artifact locations.
- **Decision log:** when/if Coppelia becomes default; rollback = omit flag.

### 1.5 `docs/WEB_GUI.md` (new — user/developer web guide)
Detailed outline:
- **Overview + screenshot/GIF** (commit a small optimized media asset under `docs/assets/`; raw artifacts stay ignored).
- **Quick start:** `.venv/bin/pip install -r requirements-web.txt`; run `python -m roboarm.web` (or documented entry); open `http://127.0.0.1:8765`; no API key needed for replay/scripted; key needed for model runs.
- **What it can do:** live run, replay artifacts, compare, gallery, prompt lab (phase), scenario studio (phase).
- **Architecture diagram** (browser ↔ FastAPI/WS ↔ worker thread ↔ harness/sim ↔ artifacts).
- **HTTP/WS API reference** (endpoint table + message schemas; link to `roboarm/web_protocol.py`).
- **Artifact roots & privacy:** reads `artifacts/`; writes `artifacts/gui-sessions/`; safe-join; no secrets in events; local-only.
- **Configuration:** `ROBOARM_WEB_HOST/PORT/TOKEN`, artifact root, spend cap, `ROBOARM_COPPELIA_*`.
- **Frontend layout:** no-build ES modules, `web/` directory, vendored Three/fonts, how to add a panel/component, design tokens (link UX addendum).
- **Testing:** Python contract tests, Playwright smoke command, fixture regeneration, `21st check`.
- **Accessibility & keyboard map** table.
- **Troubleshooting:** port in use, no runs listed (artifact root), frames 404 (npz key), WS rejected (Origin/token), WebGL unavailable, high memory (virtualization).
- **Security model:** loopback default, drive-by/CSRF/WS-Origin, token, paid-run guard, what is and isn't exposed.

### 1.6 `docs/adr/0001-additive-simulator-backend.md` (new)
- Status accepted; context (PyBullet limitations, Coppelia goals, tests/CI); decision (additive `sim_factory`, PyBullet default); consequences (duplication, safe rollback, parity burden, Edu licensing); alternatives rejected (big-bang rewrite, MuJoCo-only).

### 1.7 `docs/adr/0002-event-sourced-web-gui.md` (new)
- Context (callbacks insufficient for replay/live/multi-view); decision (append-only event/state log as source of truth; WS tail; worker-thread sim; no-build frontend); consequences (schema versioning, degraded old runs, one reducer, testability); alternatives (direct sim polling, React+backend-for-frontend now).

---

## 2. Files to update

### 2.1 `README.md`
- Intro paragraph: mention the optional CoppeliaSim backend and the web console without changing the "software-only simulation" scope sentence.
- **Setup:** keep PyBullet as the default install; add optional blocks:
  - Coppelia: link `docs/COPPELIASIM_SETUP.md`, `pip install -r requirements-coppelia.txt`, start app, `--sim-backend coppeliasim`.
  - Web: `pip install -r requirements-web.txt`, `python -m roboarm.web`.
- **CLI usage:** add `--sim-backend {pybullet,coppeliasim}` and any web command; update the "Simulation and sensor contract" section to describe both backends, coded-handle vs PyBullet segmentation, and the `segmentation_scheme` field; keep the coordinate/table constants accurate (verify against code at edit time — wrist camera is 320×240/fov75 after PR #4).
- **Evaluation:** note simulator/engine/version are recorded; Coppelia results are a separate baseline; link `docs/SIM_BACKEND_COMPARISON.md`.
- **Web GUI section:** one paragraph + screenshot + link `docs/WEB_GUI.md`.
- **Tests:** note default suite stays PyBullet/headless; Coppelia tests skip without a reachable instance; web tests use fixtures/Playwright.
- Keep the model/modality/credential paragraphs unchanged except any new env vars.

### 2.2 `AGENTS.md`
Add concise rules (the file is short; match style):
- **Simulator backends:** `roboarm/sim.py` is the default PyBullet backend and CI reference; `roboarm/coppelia_sim.py` is additive. New simulator work must implement the shared surface (`from_scenario/capture/execute/close/read_state`) and go through the backend factory; do not make Coppelia a required import for the default suite. Preserve `harness.TableSim` and `evaluation.TableSim` module globals (tests patch them).
- **Parity:** changes to physics/camera/grasp must be checked against the golden-trace parity test; record simulator/engine/version in reports; do not silently change oracle thresholds.
- **Web console:** server code in `roboarm/web*.py`, static app in `web/`; all sim access on the harness worker thread; artifact paths via the safe-join helper; loopback + token rules; no secrets in events; frontend is no-build vendored assets unless a spec changes it.
- **Artifacts/docs:** GUI sessions write to `artifacts/gui-sessions/` (already ignored via `artifacts/`); update the relevant `docs/` file with any CLI/settings/schema change.
- **Licensing:** do not commit Coppelia binaries or Edu-authored binary scenes; Coppelia Edu is local research only.

### 2.3 `.env.example`
Append (with comments, no secrets):
```
# --- Optional CoppeliaSim backend ---
# ROBOARM_COPPELIA_HOST=127.0.0.1
# ROBOARM_COPPELIA_PORT=23000
# ROBOARM_COPPELIA_ENGINE=mujoco   # mujoco|bullet|ode|newton|vortex
# ROBOARM_COPPELIA_AUTO_LAUNCH=0
# ROBOARM_COPPELIA_TEST=0          # set 1 to run Coppelia tests

# --- Optional web console ---
# ROBOARM_WEB_HOST=127.0.0.1
# ROBOARM_WEB_PORT=8765
# ROBOARM_WEB_TOKEN=               # required for non-loopback binds
# ROBOARM_WEB_ARTIFACT_ROOT=artifacts
```
Keep `OPENAI_API_KEY=your-api-key-here` as the only uncommented key.

### 2.4 `docs/MODEL_EVALUATION.md`
- Add a **"Simulator/version dimension"** subsection: every result row/manifest includes simulator, version, engine, oracle/schema version; the 2026-12-31 baseline is PyBullet 3.2.7; future Coppelia-MuJoCo runs are a separate baseline and must not be ranked against it without the parity caveat.
- Add a short "Failure taxonomy" table matching `_termination_category` (inference timeout, transport, invalid action, verification, simulator action, budget, other) and the observed 12/2/3/1 distribution.
- Link `SIM_BACKEND_COMPARISON.md` and `WEB_GUI.md`.

### 2.5 `docs/PRIOR_ART_LEARNINGS.md`
- In "Actions for this repository," add: (6) expose a richer action/feasibility contract and simulator parity harness; (7) build the event-sourced web trace/replay console. Keep the existing patent/legal caveats.

### 2.6 `requirements` files
- `requirements.txt` stays `numpy` + `pybullet==3.2.7`.
- New `requirements-coppelia.txt`: `coppeliasim-zmqremoteapi-client==2.0.4` (pulls `pyzmq`, `cbor`); optionally note a separate `requirements-web.txt`: `fastapi`, `uvicorn[standard]`, `websockets` (and `pillow` only if server-side image encoding needs it; prefer the existing stdlib PNG encoder). Pin versions after the spike resolves them; do not guess.

---

## 3. Documentation for tests and operations

### 3.1 Test documentation (in spec + test module docstrings)
- `tests/test_coppelia_sim.py` module docstring: skip conditions, `ROBOARM_COPPELIA_TEST=1`, health-check behavior, how to run.
- `tests/fixtures/parity/README.md`: how golden traces are recorded/replayed and their tolerance meaning.
- `web/README.md` (small): frontend architecture, how to vendor Three/fonts, how to run Playwright, design-token source (link UX addendum).

### 3.2 Runbooks (can live inside `COPPELIASIM_SETUP.md` / `WEB_GUI.md`)
- **Release/evaluation runbook:** clean venv → run unittest → run scripted catalog → (optional) Coppelia parity → live matrix with modality labels → archive run id → update `MODEL_EVALUATION.md` with simulator/engine columns.
- **Incident runbook:** Coppelia socket drop → classify `simulator_error`, restart instance, preserve artifacts; web server port conflict; artifact cache corruption (delete `artifacts/.web-cache`).

---

## 4. Definition of done for "everything is documented"

- [ ] All files in §1 created with the outlined sections; all §2 files updated; no contradictory camera/constant values (verify against code at the landing commit).
- [ ] Every new CLI flag, env var, settings key, artifact/event/state field, and API route appears in both its code docstring and the relevant doc.
- [ ] `README.md` quick-start commands are copy-paste runnable from repo root.
- [ ] `docs/COPPELIASIM_SETUP.md` verified against the installed 4.10 path; `docs/SIM_BACKEND_COMPARISON.md` contains real Phase-0 numbers (not placeholders) or explicitly marks them pending.
- [ ] `docs/WEB_GUI.md` includes a real screenshot/GIF and the keyboard map.
- [ ] ADRs record the two big irreversible-ish choices.
- [ ] No secrets, no `artifacts/` content, no Coppelia binaries/Edu `.ttt` committed; media assets are small and license-clean (Franka attribution retained).
- [ ] The master index in the plan directory is copied to `docs/` (or converted to `docs/ROADMAP.md`) so the plan survives outside the agent cache.
