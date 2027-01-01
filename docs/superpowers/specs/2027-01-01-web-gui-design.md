# Design: Future Web GUI with In-Browser 3D Viewer ("mview") for RoboArm

> **Companion docs (same folder):** `2027-01-01-00-master-documentation-index.md` (start here), `2027-01-01-03-ux-visual-design-and-features.md` (v3 visual system, screen specs, 15 features, MCP references), `2027-01-01-04-repo-documentation-manifest.md` (in-repo docs to write). This spec is v2.1; the UX addendum in file 03 extends it.

- **Status:** DRAFT v2.1 — key decisions locked 2027-01-01 (§16). Committed in `docs/superpowers/specs/`; scheduled **after** Coppelia Phase 0–1.
- **Date:** 2027-01-01
- **Verified against repo HEAD:** `326e487` (PR #4 wrist-camera remount).
- **Depends on:** Nothing strictly — the GUI works with the PyBullet backend first; the Coppelia backend plugs in later. A shared neutral state hook (§5) is a prerequisite for a rich live 3D view.
- **v2 changes:** independent builder review incorporated — harness state/control gaps (§5), artifact/replay reality (§9), asset route (§8.2), session/artifact roots and safe IDs (§10), single-session cardinality (§11), localhost drive-by security (§12), paid-model picker policy (§13), stack recommendation (§14), and corrected camera intrinsics (§3.5).

---

## 1. Intent and why

Today RoboArm's only visual surfaces are the PyBullet desktop window (`--gui`), saved artifact files, and terminal logs. The user wants a **future web GUI** with an embedded 3D viewer ("mview"), interactions, and the important supporting features, so episodes can be watched, inspected, replayed, and controlled from a browser — for demos, debugging perception, comparing backends/models, and reviewing benchmark runs without a local PyBullet/Coppelia window.

This is a **separate, later project** from the Coppelia backend. It must work with **both** PyBullet and Coppelia because it consumes backend-neutral observations, actions, and a new neutral state snapshot.

### Terminology clarification needed (Open Decision D1)
"mview" appears nowhere in the repo. It could mean:
1. a generic in-browser **3D model/scene viewer** (assumed; recommended **Three.js**),
2. Google's `<model-viewer>` web component (good for static glTF, poor for articulated joints/frustums/picking),
3. a specific internal/third-party MView component (would replace §8 and possibly the stack).

The design keeps the scene/rig behind a small viewer interface so the renderer is replaceable. Confirm meaning before W1 asset work.

---

## 2. Goals, non-goals, anti-goals

### Goals
- Live episode view: 3D scene (table, robot, objects, camera frustums), RGB/depth/segmentation panels, action/model/verification feed.
- Replay saved runs from `artifacts/.../events.jsonl` + `.npz`, with turn scrubbing — including **degraded replay for existing runs** and rich replay for runs recorded after the state hook lands.
- Interactions: orbit/pan/zoom, object picking/inspection, scenario/seed controls, start/stop, optional manual action injection, backend/model selection.
- Reuse the harness callback contract and extend it **additively** (optional kwargs defaulting to current behavior; existing tests/callers untouched).
- Physics stays authoritative in Python; the browser is renderer/controller only.
- Localhost-first; the only internet traffic remains LLM inference to OpenCode Go.

### Non-goals (first version)
- Physics in the browser (no WASM port of Bullet/Coppelia).
- Replacing the CLI or benchmark runner.
- Multi-user/cloud hosting or real-robot teleoperation.
- A full RViz replacement.
- Deterministic "shadow re-simulation" of old runs (optional later; PyBullet-only, not guaranteed identical).

### Anti-goals
- The browser must not become a second source of truth for object state.
- The LLM key must never reach the browser.
- The GUI must not break the Python-only workflow or write into benchmark episode directories.
- Do not claim rich replay (articulated robot + true object motion) for artifacts that never recorded that state.

---

## 3. What the repo actually provides today (verified)

### 3.1 Harness callbacks are narrower than a GUI needs
`roboarm/harness.py:run_episode` owns the sim (`sim = TableSim.from_scenario(...)`, closed in `finally`) and exposes exactly three callbacks:
- `on_observation(turn, Observation)` — camera frames + perceived objects only.
- `on_request(trace_dict)` — model request/response telemetry.
- `on_action_result(turn, Action, ActionResult)`.

They do **not** receive the sim. Therefore a live 3D view cannot currently get: joint angles, finger width, EE pose, ground-truth object poses/quaternions/velocities, `held`, sim time, or the timing locals (`perception_s/inference_s/simulation_s/total_s`, which are only printed). Verification is returned on success and otherwise folded into a rejected-action string. There is also **no cancel event, pause gate, or action-injection queue**, and `sim.execute` blocks for 180/120 internal steps; cross-thread PyBullet calls on one client are unsafe. The finest existing granularity is one pre-action observation per turn plus post-action result callbacks carrying no state.

**Consequence:** the rich live protocol in §6 is **not reachable through today's three callbacks**. §5 defines the additive hooks required. This is the single biggest prerequisite.

### 3.2 Artifact schema (what replay really has)
`benchmarks/live_evaluation.py:EpisodeArtifacts` writes:
- `events.jsonl` with exactly four event kinds: `observation`, `model_request`, `action_result`, `episode_end`.
- Observation events point at `turn-NNN-<stage>.npz` + `.json`. The npz keys are `rgb`, `depth_m`, `segmentation_ids`, and `auxiliary_0_rgb/depth_m/segmentation_ids` (the wrist is `auxiliary_0`).
- Sidecar JSON has camera matrices/eye/target and `ObjectEstimate` fields — perceived cm x/y/**height**/width, **no orientation and no ground-truth pose**.
- Nothing persists joint angles, EE pose, object quaternions, held state, or sim time.
- There are **no per-camera PNG files**; every image must be rendered server-side from npz.
- `action_result` events can carry `"action": null` (invalid-JSON rejection); a turn can contain up to 5 batched action results plus rejections; frames are pre-action only.
- `summary.json` episodes contain **absolute, machine-specific `artifact_dir` paths** — never trust them for file IO.
- Other artifact roots exist (`artifacts/calvin-agentic`, `artifacts/libero-agentic` via `benchmarks/converted/*`).

### 3.3 Camera contract (current HEAD — read from `CameraInfo`, do not hardcode)
- Workspace: 320×240, fov 60°, near 0.05, far 2.0, eye `(0.45,0,1.45)`, target `(0.45,0,0.625)`.
- Wrist (`auxiliary_0`, remounted in PR #4): **320×240**, fov **75°**, near 0.015, far 0.8; live mount eye local `(0.05,0,-0.105)`, target local `(0.05,0,0.095)`, up local `(1,0,0)`.
- `CameraInfo` also carries `table_z_m=0.625` and `workspace_origin_m=(0.15,-0.3)`. Goal `(54,8)` cm lives in `scenarios.py`; verification tolerance is 3 cm while scoring tolerance is 5 cm — both real, do not conflate.
- Segmentation masks pack link index in high bits; colorization/instance extraction must apply `seg & ((1<<24)-1)` exactly as `perception.py` does.
- Name collision: `ObjectEstimate.height_cm` is measured center elevation; `SimObject.height_cm` is the cube's physical size. Label them differently in the UI.

---

## 4. Architecture

```
┌──────────────────────────────┐       HTTP REST + WebSocket       ┌────────────────────────────────┐
│        Browser (SPA)         │ ◄───────────────────────────────► │ Python web server (FastAPI)     │
│  mview/Three.js + panels     │  JSON snapshots; images via URL    │  EpisodeSession manager (1 live) │
│  timeline / inspector        │                                    │  worker thread → run_episode     │
└──────────────────────────────┘                                    │  control: cancel/pause/inject   │
                                                                    │  state hook → WS broadcast queue │
                                                                    │  Artifact replay reader (npz)    │
                                                                    └───────────────┬─────────────────┘
                                                                                    │ local FS (safe-join)
                                                                                    ▼
                                                                     artifacts/live-evaluation,
                                                                     artifacts/gui-sessions (new),
                                                                     other read-only roots
```

- **Backend:** FastAPI + uvicorn. Add optional `requirements-web.txt` (`fastapi`, `uvicorn[standard]`, `websockets`).
- **Threading:** the synchronous harness runs in a **worker thread**; all sim reads/writes stay on that thread. Callbacks push snapshots onto a thread-safe queue; the asyncio layer drains it to WebSockets. Never call the sim from the event loop or another request thread.
- **Frontend:** recommended no-build vanilla ES modules + locally vendored Three.js (§14); same-origin static serving by FastAPI.

---

## 5. Prerequisite: additive harness state and control hooks

These are planned backend changes (not yet implemented). They must be **additive** so current callers and tests are unaffected.

### 5.1 Neutral state schema
Add a backend-neutral state object (new `roboarm/state.py` or extend `types.py`):

```
ObjectState: body_id, name, color, position_m[3], quaternion_xyzw[4],
             linear_velocity[3], angular_velocity[3], held: bool
SimState:    backend: "pybullet"|"coppeliasim", physics_engine: str|None,
             sim_time_s: float, step_count: int,
             joint_positions_rad: tuple[float,...], finger_positions: tuple[float,...],
             ee_position_m[3], ee_quaternion_xyzw[4],
             objects: tuple[ObjectState,...], held_id: int|None
```

Add `read_state(self) -> SimState` to `TableSim` (PyBullet: `getJointState`/`getLinkState`/`getBasePositionAndOrientation`/`getBaseVelocity`) and to `CoppeliaTableSim` (remote-API equivalents). This is the same neutral interface the Coppelia design calls "V2"; doing the PyBullet half first unblocks the GUI.

### 5.2 Harness hooks
Extend `run_episode` with optional kwargs (all default `None`/current behavior):
- `on_state(turn, phase, state, timing=None, verification=None)` — invoked **on the worker thread** after each observation (`phase="observation"`) and after each action (`phase="action"`), built from `sim.read_state()`. Pass the already-computed timing locals and any `PlacementVerification`.
- `control: RunControl | None` — a small object holding:
  - `cancel_event: threading.Event` — checked at turn and action boundaries; raises/returns a cancelled outcome.
  - `pause_event: threading.Event` — when set, the worker waits at a boundary (with a short poll) until cleared or cancelled.
  - `action_queue: queue.Queue[Action]` — for manual mode; drained on the worker thread.
- `mode: "model" | "scripted" | "manual"` (default `"model"`):
  - `model` = today's loop.
  - `scripted` = the existing six-action baseline, but routed through a callback-emitting runner (refactor the action list in `evaluation.py` into a reusable sequence so the CLI and GUI share it).
  - `manual` = sim-only loop: emit state, block on `action_queue`, execute injected `move`/`gripper` (handle `done` in the session layer, since `sim.execute` does not implement it), emit state.
- Web sessions always pass `gui=False`.

### 5.3 Stop latency reality
Cooperative cancel is only checked at boundaries. During an LLM call, Stop can lag up to roughly the request budget (20 s timeout × 3 attempts + backoff ≈ 60+ s). For v1: cooperative stop + worker thread, and clearly show "stopping…". **Future hardening:** run each episode in a **subprocess** whose stdout/events the server tails, so Stop can terminate the process immediately; artifacts already make post-hoc recovery feasible. Do not promise instant stop in v1.

### 5.4 Timing and verification
- Include `perception_s`, `inference_s`, `simulation_s`, `total_s` in the state message (the harness already computes them).
- Emit structured verification on both success and failed `done` claims (the failed path already calls `verify_placement` before rejecting; forward that object instead of only the string).

---

## 6. Live state protocol (worker → browser)

Turn snapshots are JSON; arrays/images are referenced by URL, never base64 in the socket.

```json
{
  "type": "turn_state",
  "episode_id": "ses_...",
  "turn": 3,
  "phase": "action",
  "frame_id": 7,
  "sim_backend": "pybullet",
  "physics_engine": "Bullet",
  "sim_time_s": 0.75,
  "step_count": 180,
  "robot": {
    "joint_positions_rad": [0.1,-0.5,0.0,-2.2,0.1,1.8,0.8],
    "finger_positions": [0.0,0.0],
    "ee_position_m": [0.45,0.0,0.72],
    "ee_quaternion_xyzw": [1,0,0,0]
  },
  "objects": [
    {"id": "body-5", "name": "blue-cube", "color": "blue",
     "position_m": [0.43,-0.12,0.65], "quaternion_xyzw": [0,0,0,1],
     "held": false}
  ],
  "cameras": {
    "workspace": {"width":320,"height":240,"fov_deg":60,
      "eye_m":[0.45,0,1.45],"target_m":[0.45,0,0.625],
      "rgb_url":"/api/sessions/{id}/frames/3/workspace/rgb.png",
      "depth_url":".../depth.png", "seg_url":".../seg.png"},
    "wrist": {"width":320,"height":240,"fov_deg":75, "rgb_url":"..."}
  },
  "last_action": {"kind":"move","x_cm":30,"y_cm":30,"z_cm":15,
                  "accepted":true,"detail":"..."},
  "verification": null,
  "timing_s": {"perception":0.012,"inference":3.4,"simulation":0.21,"total":3.7}
}
```

Terminal: `{"type":"episode_end","success":true,"verification":{...},"error":null,"artifact_dir_ref":"<opaque>"}`.

### Client → server
- `start_episode` `{mode, scenario, seed, variation_cm, max_turns, model_id, sim_backend}`
- `stop_episode`, `pause`, `resume`, `step_once`
- `manual_action` `{kind:"move",...}` / `{kind:"gripper",state}` / `{kind:"done",...}` (manual mode)
- `load_run` `{run_ref}` + `seek_turn` `{turn}` (replay)

---

## 7. REST API

- `GET /api/health` → `{status, pybullet:bool, coppelia:bool, coppelia_version?}`
- `GET /api/scenarios` → names, object layouts, goal (from `scenarios.py`)
- `GET /api/models` → cached catalog + default + paid flags (§13)
- `POST /api/sessions` → start one live episode (409 if one is active, §11)
- `POST /api/sessions/{id}/stop|pause|resume|step`
- `POST /api/sessions/{id}/actions` → manual action
- `GET /api/sessions/{id}` → latest snapshot
- `GET /api/sessions/{id}/frames/{turn}/{camera}/{channel}.png` → render from the session's in-memory/latest npz or frame buffer
- `GET /api/runs` → index of replay runs across configured roots
- `GET /api/runs/{run_ref}/episodes` → episodes (server-built index; opaque refs)
- `GET /api/runs/{run_ref}/episodes/{ep_ref}/events` → raw `events.jsonl`
- `GET /api/runs/{run_ref}/episodes/{ep_ref}/frames/{turn}/{camera}/{channel}.png` → render from the event's `sensor_file` npz key
- `WS /ws/sessions/{id}` → live stream

Frame rendering (server-side, stdlib PNG encoder already exists in `intent._png_bytes`, or Pillow if declared):
- RGB direct; depth → grayscale or metric colormap; segmentation → stable id colors with the `& ((1<<24)-1)` mask and a legend. Cache rendered PNGs under a **cache dir outside episode dirs** (e.g. `artifacts/.web-cache/`, already ignored via `artifacts/`, or a temp dir) keyed by source path/mtime/key. Never write into a benchmark episode folder.

---

## 8. Frontend layout and the mview viewport

### 8.1 Layout
```
Top bar: scenario ▾ seed variation model ▾ backend ▾ mode ▾ [Start] [Stop] [Pause]
Left: scenario object hierarchy + robot joint telemetry
Center: mview 3D viewport (orbit/pan/zoom, picking, frustums, goal ring, trails)
Right tabs: Cameras | Objects | Actions | Model | Artifacts
Bottom: timeline (⏮ ▶ ⏭ step, turn scrubber, speed) + status/timing/WS indicator
```

### 8.2 3D assets and the Panda problem
The repo has **no robot assets**; the only known-good Panda URDF/meshes ship inside the installed `pybullet_data` package, which the browser cannot read.
- **W1 approach:** FastAPI resolves the `pybullet_data` path in the active venv and mounts **only** the `franka_panda/` subtree read-only at a locked route (e.g. `/assets/panda/...`). The browser loads `panda.urdf` with a Three.js URDF loader using an explicit joint map (`panda_joint1..7`, the two finger joints) to the ordered `joint_positions_rad`/`finger_positions` arrays. Provide a primitive-box arm fallback if meshes/URDF fail. Add a Franka asset attribution note.
- **Later:** commit a converted, compressed GLB once the rig is validated; do not depend on a Coppelia export for v1. For a Coppelia-only deployment (no PyBullet install), package the Panda assets separately.
- Table/floor/cubes/goal ring/frustums are generated procedurally in Three.js from the same dimensions.

### 8.3 Rendering rules
- Three.js is Y-up; convert Z-up meter snapshots with a root `rotation.x = -π/2` (or explicit axis swap) once.
- Articulate the robot by setting named joint node rotations from state; tween object/EE transforms between turns (short) rather than snapping.
- Camera frustums built from `CameraInfo` fov/aspect/near/far and eye/target; clicking a frustum selects that feed.
- Picking raycasts object meshes via `mesh.userData.bodyId`; inspector shows id, name, color, world + workspace-cm pose, height (physical vs estimated), held, segmentation id.
- Optional depth point cloud using the same intrinsics/unprojection math as `perception.py`, ported to JS.
- Goal marker at `(54,8)` cm with the 3 cm verification ring (and a toggle for the 5 cm scoring ring).
- Trails for EE and objects (toggle).

### 8.4 Must-have interactions (MVP)
1. Live 3D scene from `SimState` (or degraded markers for old replays).
2. Orbit/pan/zoom + reset + presets (workspace POV, wrist POV, top).
3. Object picking + hierarchy/inspector.
4. Camera frustums + RGB/depth/seg panels (wrist labeled), colormap toggle.
5. Timeline replay: play/pause/step/scrub by **turn**; show batched actions within a turn in the feed (frames are pre-action).
6. Scenario runner form with Start/Stop/Pause and clear running state.
7. Action feed with accepted/rejected, detail, timing, rejection highlighting, verification banner.
8. Artifact links (PNGs, npz, events.jsonl, manifest/result).
9. WS/health/backend indicators and turn/sim-time counters.

### 8.5 Advanced (post-MVP)
Manual action injector; joint target-vs-actual bars; trails; split/quad camera + fullscreen; model inspector (summary JSON, prompt version, latency/retries/usage, raw response); run-comparison dashboard (per-scenario rates, Wilson intervals, failure categories from `live_evaluation`); video export (MediaRecorder or optional ffmpeg); themes/a11y; layout persistence.

---

## 9. Replay: rich vs degraded (important)

Because old artifacts lack transforms, replay has two modes:

- **Rich replay (new runs):** after §5 lands, `EpisodeArtifacts` additionally records a per-turn `state` event / `turn-NNN-state.json` from `SimState` (joints, EE, object poses, held, sim time). The shared renderer animates the full robot and objects.
- **Degraded replay (existing runs):** render camera channels from npz, show perceived cube markers from the sidecar cm estimates (clearly labeled "perception estimate"), the action/model/verification feed, and a static or hidden robot. Do **not** invent ground-truth motion.
- Seek semantics: scrubbing selects a **turn**; show that turn's pre-action frame and list all actions/results for the turn. There is no sub-action frame.
- Optional later: deterministic shadow replay of accepted actions through a fresh PyBullet sim to reconstruct motion — explicitly PyBullet-only, not guaranteed identical, and not part of "replay without re-running."

---

## 10. Session storage, run indexing, and safe IDs

- **Read-only replay roots:** default `artifacts/live-evaluation`; also discover `artifacts/calvin-agentic` and `artifacts/libero-agentic` if present. Index episodes by walking for `manifest.json`/`events.jsonl`; cross-check `summary.json` but never use its absolute `artifact_dir` for IO.
- **Interactive GUI episodes:** write to a **separate** `artifacts/gui-sessions/<session-id>/` root reusing `EpisodeArtifacts` with a GUI manifest and a server-maintained index. Do not drop ad-hoc GUI runs into `live-evaluation` (they lack `summary.json` and would pollute benchmark listings). If a GUI run should enter comparisons, write a full matrix-shaped run including `summary.json`.
- **Opaque references:** the server assigns opaque `run_ref`/`ep_ref`/`session_id` values mapped server-side to relative paths. Every file route goes through one safe-join helper: `(root / user_path).resolve()` must remain `root.resolve()`-relative (`is_relative_to`), with allow-listed filenames and npz keys. This covers npz extraction, raw downloads, and frame caching.

---

## 11. Concurrency model

- **One active live episode per server process.** A second `start_episode` returns `409 Conflict` (or queues, but v1 chooses 409). Unlimited read-only replay can happen concurrently.
- Keep an id→session map so multi-session can be relaxed later; the UI disables Start while active and shows the active episode.
- Rationale: multiple sims + worker threads + parallel paid model calls multiply CPU, cost, and rate-limit risk.

---

## 12. Security baseline (localhost is not automatically safe)

- Default bind `127.0.0.1`.
- Validate `Host` and WebSocket `Origin` against loopback origins; reject mismatches (a token-less localhost port is reachable by local processes and by browser drive-by requests, since cross-origin WS handshakes to localhost are not blocked by SOP).
- Honor `ROBOARM_WEB_TOKEN` on loopback too when set: REST via `Authorization: Bearer`, WebSocket via a short-lived query param. Non-loopback bind **requires** a token.
- One path-confinement/allow-list helper for all artifact, asset, frame, and cache routes (§10).
- The LLM key stays server-side; model responses are rendered as text/JSON, never injected as HTML.
- CORS restricted to the local dev origin in development; same-origin in production.

---

## 13. Model picker and paid-use guard

- `settings.MODEL = "muse-ember-1.1"` is the **paid** model; the free list comes from `discover_free_models()` (network, ~15 s timeout, image-capable only) and Muse is normally added only by explicit `--include-muse`.
- Server: cache the catalog with a short TTL plus stale/last-good fallback; always merge `settings.MODEL` with its known `text+image` modality and a `paid: true` flag.
- Default the form to a **free image-capable** model when one exists; otherwise require an explicit choice. Require a confirmation step for Muse or any unknown-priced ID. Reject text-only IDs up front (the harness already enforces `REQUIRE_IMAGE_INPUT`). Allow manual model entry.

---

## 14. Frontend stack recommendation

The repo is Python-only (no `package.json`, no JS tests/tooling; AGENTS.md describes a Python workflow). The full dashboard surface is large, but the high-frequency 3D transform path should live outside any framework's render cycle regardless.

- **Recommended:** no-build vanilla ES modules + a **locally vendored, pinned Three.js + addons** under `web/vendor/` (no runtime CDN — works offline/localhost), served same-origin by FastAPI, with a small framework-agnostic store/protocol module. Python `unittest` covers the backend protocol, readers, path guards, and session logic.
- **Reassess at W4:** migrate to Vite + React + TypeScript + R3F only if the comparison dashboard/inspector scope lands in v1 or the UI grows. If the full comparison dashboard is required in v1, choose React now.

Proposed layout (no-build):
```
roboarm/web_server.py      # FastAPI app, session manager, REST + WS
roboarm/web_artifacts.py   # run/episode/npz readers, safe paths, PNG render/cache
roboarm/web_protocol.py    # SimState/Observation -> JSON snapshot
roboarm/state.py           # SimState + read_state() protocol (§5)
web/index.html, web/src/*, web/vendor/three...
requirements-web.txt
```

---

## 15. Phased plan

- **W0 — Contract + hooks:** add `SimState`/`read_state` (PyBullet), additive `on_state`/`RunControl`/mode hooks in `harness.py`, and `web_protocol.py` + FastAPI skeleton (`/api/health`, `/api/scenarios`, WS streaming a scripted PyBullet episode). Python tests for protocol/path guards.
- **W1 — Read-only live viewer:** vendored Three.js scene (procedural table/cubes + Panda via mounted `pybullet_data` URDF), camera panels, action feed, Start/Stop for PyBullet.
- **W2 — Replay + timeline:** run indexing, npz frame endpoints + cache, degraded replay for old runs, turn scrubber; add artifact `state` recording for rich replay.
- **W3 — Interactions:** picking/inspector, frustums, presets, goal ring, trails, pause/step, manual action injector, backend/model selectors, paid guard.
- **W4 — Dashboard/hardening:** run comparison, model inspector, video export, token/Origin auth, optional subprocess isolation for instant stop, optional React migration, Coppelia backend in the session manager.

The Coppelia backend enters at W1/W3 through the same `read_state`/session interface; no GUI rewrite.

---

## 16. Decisions

### User decisions locked (2027-01-01)
1. **D1 — "mview" = generic interactive 3D viewport built with Three.js** (not `<model-viewer>`, not a mandated external MView). Keep the renderer behind a small viewer interface in case this changes.
2. **D4 — Harness hooks approved:** additive, default-preserving `SimState`/`read_state()`, `on_state`, and `RunControl` changes to `harness.py`/`types.py`/`sim.py` are in scope when the GUI is built; existing tests and patch targets must keep passing.
3. **D8 — Ordering:** **Coppelia Phase 0–1 is built first**; the web GUI is the subsequent project. The shared `read_state()` hook may be pulled forward into the Coppelia work if convenient.

### Builder calls (recorded defaults; correct only if wrong)
- **D2 Stack:** no-build vanilla ES modules + locally vendored, pinned Three.js under `web/vendor/` (no runtime CDN), same-origin via FastAPI. Reassess Vite/React/R3F at W4 only if the comparison dashboard lands in v1.
- **D3 MVP scope:** W0–W2 = read-only live viewer + artifact replay/timeline; manual action injection and joint telemetry in W3.
- **D5 Panda asset:** FastAPI mounts only the installed `pybullet_data/franka_panda/` subtree read-only at a locked route; browser URDF loader + explicit joint map, primitive fallback, attribution note. Commit a converted GLB only after the rig is validated.
- **D6 Sessions/storage:** read-only replay roots (default `artifacts/live-evaluation`, plus converted-suite roots); interactive GUI episodes in separate `artifacts/gui-sessions/` with opaque server-mapped IDs and one safe-join helper.
- **D7 Auth:** bind loopback; validate `Host`/WS `Origin`; honor `ROBOARM_WEB_TOKEN` when set; non-loopback bind requires a token.
- **Concurrency:** one active live episode per server process (409 on a second start); unlimited read-only replay.

---

## 17. Risks

- The harness hook change touches the shared episode path; mitigate with additive optional kwargs and the existing test suite as the gate.
- Rich replay depends on a schema extension; old runs remain degraded — set expectations in the UI.
- Articulated URDF loading/joint mapping can consume time; primitive fallback + explicit joint map.
- Stop latency during LLM calls; cooperative v1, subprocess isolation later.
- Scope creep into a full dashboard; W0–W2 is the shippable core.
- If "mview" is a mandated internal component, §8/§14 are replaced; confirm D1 early.
- Browser drive-by requests to an unauthenticated localhost port; mitigated by Origin/Host checks and optional token.
