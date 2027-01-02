# Perception v2 Design: a research-backed replacement for the oracle-sensor pipeline

- **Status:** Design only. No code in this document's PR. For owner review before any
  implementation PR.
- **Base:** `origin/master` `00692b2`. Audit input:
  `artifacts/perception-audit-2027-01-02/REPORT.md` (gitignored; read in full for this design).
- **One-line proposal:** Replace renderer-segmentation + 4-colour palette classification with a
  task-conditioned, tracker-owned perception session — open-vocab detection/segmentation from RGB
  (SAM 3 primary; Grounding DINO + SAM 2 fallback), depth used only for robust 3D lifting, and a
  K1-style receipt (annotated RGB with persistent region ids + structured metric/uncertainty
  summary) handed to the existing VLM harness loop; the sim segmentation oracle is demoted to an
  explicitly-flagged scoring/test provider behind the same interface.

> Citation rule for this document: every external claim cites a URL actually fetched during the
> research pass (listed in §12). Statements derived by analogy to RoboArm are marked
> *(inference)*. Anything not fetched is marked *unverified* and nothing depends on it.

---

## 1. Why replace, not patch (audit findings, restated as design drivers)

The 2027-01-02 audit verdict, verified against master code in this pass:

1. **The detector is the renderer.** `BulletCamera.capture()` asks TinyRenderer for
   `ER_SEGMENTATION_MASK_OBJECT_AND_LINKINDEX` (`roboarm/camera.py:44-50`); `perceive()` iterates
   `np.unique` segmentation ids — there is no proposal/detection stage at all
   (`roboarm/perception.py:96-118`). Perfect boundaries, zero split/merge errors, and cross-view
   identity are free because they are ground truth, not perception.
2. **Identity is a closed palette.** An instance survives only if its median RGB is within
   `COLOR_MATCH_MAX_SQDIST = 12000` of one of four hand-calibrated tuples
   (`roboarm/constants.py:18-24`, `roboarm/perception.py:127-132`). Audit probes (§3 of the audit):
   purple/grey/pink/magenta/brown cubes are *dropped entirely*; orange→"red" and teal→"green" are
   *silently mislabelled*; a balanced two-tone object vanishes. `Color = Literal[4]`
   (`roboarm/types.py:8`) makes a fifth class unrepresentable in the type system.
3. **Sim bookkeeping leaks into the model API.** The model summary exposes `body-N`,
   `segmentation_id`, and literally tells the model `"segmentation_ids": "PyBullet body IDs"`
   (`roboarm/intent.py:265-275`); done-claims must name a `body-N`
   (`roboarm/intent.py:332-334`); harness verification expects `f"body-{target.body_id}"`
   (`roboarm/harness.py:890`); the scripted baseline selects its target by
   `item.segmentation_id == target.body_id` (`roboarm/evaluation.py:95`). None of this exists for a
   real camera or a second backend's handles.
4. **Height is an extreme-value statistic.** `height_cm` is max-z of visible points
   (`roboarm/perception.py:155`); the audit's depth-noise probe (σ=1 cm) inflates a 5 cm cube to
   8.39 cm at confidence still 1.0, and `grasp_z_cm` in the summary inherits the corruption.
   `roboarm/types.py:94-98` already flags this.
5. **Stateless, single-frame, no identity over time.** `perceive()` is per-capture
   (`roboarm/perception.py:3-5`); `<5` segmented px ⇒ absent; no occluded/last-seen state — the
   open step 1 of `docs/VISION_OCCLUSION_ARCHITECTURE.md:44`. Cross-view fusion keys on the shared
   renderer id (`roboarm/perception.py:188-208`), which a real detector does not provide.
6. **The actionable channel cannot express the tasks.** No class label beyond colour, no
   orientation, parts, relations, containment/support, affordances, unknowns, or uncertainty
   vocabulary (`roboarm/types.py:82-132`). "The mug behind the book" is unrepresentable even with
   perfect detection.

Conclusion (audit §4, agreed): these are architectural gaps, not tuning. The replacement below
keeps the plumbing that is genuinely good (§8.1) and replaces the sensing core.

## 2. Requirements for genuine intelligence tasks

Derived from the owner intent and the audit blockers. `MUST` = v2 acceptance, `SHOULD` = v2 or
fast-follow.

| # | Requirement | Level |
|---|---|---|
| R1 | **Open-vocab discovery:** objects named only in the task ("mug", "tape measure") are found without a scene-specific class list; objects named nowhere are still retained as *unknown* regions, never silently dropped for being unclassifiable. | MUST |
| R2 | **Referring expressions:** "the mug behind the book", "the leftmost cube", "the tall one" resolve to a specific object id, using geometry + relations, with the resolution inspectable in logs. | MUST (resolution), detected via R3 |
| R3 | **Relations:** pairwise spatial relations (left/right/near/far/behind-in-camera-frame), support (`on_top_of`), and containment (`inside`, inferred and flagged) between tracked objects. | MUST for spatial/support; containment SHOULD |
| R4 | **Pose/shape/parts:** per-object size (AABB extents), top height (robust), yaw/p principal axis where estimable, dominant-colour *attribute* (not identity). Parts (handle, rim) SHOULD via part-prompted segmentation. | MUST size/height/yaw-estimate; parts SHOULD |
| R5 | **Change detection:** per-turn diff — appeared / moved (Δcm) / disappeared / now-occluded — so the model need not diff raw numbers across history. | MUST |
| R6 | **Uncertainty communication:** detection score, geometry quality, pose uncertainty (±cm), and visibility state are separate, visible to the model, and gated in code for grasp/done (not prompt-only). | MUST |
| R7 | **Task-relevant abstraction:** the summary is a *receipt* sized to the task and scene (top-N relevant + all unknowns capped), not a dump of raw masks/points. Annotated images let the VLM verify visually. | MUST |
| R8 | **Persistent identity:** tracker-owned ids survive occlusion, camera motion, and close approach within an episode; a stale (occluded) pose is labelled stale, never presented as a fresh measurement. | MUST |
| R9 | **Backend neutrality:** identical perception behaviour from PyBullet `CameraFrame` and Coppelia `CameraFrame` (same RGB+depth+calibration contract); simulator segmentation/handles are never a perception input outside the flagged oracle mode. | MUST |
| R10 | **CI honesty:** the full test suite runs headless, offline, with no model weights and no downloads; real detectors are opt-in and never imported on the CI path. | MUST |
| R11 | **Real-robot path:** every v2 component is chosen from models that consume ordinary RGB (+ optional depth) so the same code path works on a physical camera later; sim-only shortcuts are confined to the oracle provider. | MUST (design), real-robot validation out of scope |

## 3. Primary prior research: identification

### 3.1 The match: Robo-Harness K1 (Li et al., 2026)

**Zexi Li et al., "Robo-Harness K1: Harnessing Robot-Use Agents via Perception Augmentation",
arXiv:2609.29389 (Sep–Nov 2026).** Fetched: <https://arxiv.org/abs/2609.29389>,
<https://arxiv.org/html/2609.29389v2>.

Why this is *the* paper the owner means by "an LLM/VLM controls a robot through a harness/tool-calling
loop" — the identification argument, in decreasing strength:

1. **It is literally a harness for a VLM robot-use agent.** The agent is a frozen general VLM
   (Gemini 3.7 Flash / "GPT-6 Astra" in the paper) that "stays intact and controls the robot through
   an agentic loop of tool calls and observed effects" — the same hosted-chat-VLM shape as
   RoboArm's `choose_actions` (`roboarm/intent.py:232`), not a trained VLA policy and not a coding
   agent writing its own controllers.
2. **Perception is exposed as callable tools, queried mid-task, with images in the loop.** Four
   tool families (region grounding, depth/geometry, anchor tracking, grasp candidates); queries
   return "receipts" (measurements) *and* overlays on the RGB views the VLM already consumes; the
   agent chains queries to resolve uncertainty *before* committing to a motion, then "measures again
   after it acts." RoboArm's current loop already does the outer shape of this (fresh capture →
   summary+images → action → fresh capture, `roboarm/harness.py:829-857`), but its perception is
   pushed wholesale into the prompt each turn with no query step — exactly the gap K1 fills.
3. **Spatial failure diagnosis matches RoboArm's observed failure mode.** K1's RGB-only Gemini
   baseline names the right objects semantically yet sweeps the gripper ±14 cm in six consecutive
   calls trying to centre over a bowl, reaching 5% on Spatial tasks and falsely declaring completion
   in a third of failures. The paper's thesis — "the model understands the scene in 2D but cannot
   recover the 3D relations that motion requires" — is precisely what RoboArm's body-N/colour
   summary cannot fix by prompt edits.
4. **Completion is a claim the harness checks and lets the agent correct within budget** — RoboArm
   already implements this pattern (`verify_placement` after a `done` claim,
   `roboarm/harness.py:881-918`); K1's ablation shows perception tools + completion feedback are
   synergistic (LIBERO-PRO 10% → 30% perception-only, 70% both; RoboTwin 0% → 30%), which validates
   keeping RoboArm's verifier authoritative while replacing the perception feeding it.

#### K1 extraction (what v2 borrows, specifically)

| Aspect | K1 as fetched | Transfer to RoboArm v2 |
|---|---|---|
| Perception inputs actually used | RGB views to the VLM; harness-side RGB-D + camera calibration + TCP pose + gripper opening. Depth is consumed by tools, not shown as an image modality to the model. | Same split: `CameraFrame` RGB-D stays harness-side; the model receives RGB + text receipts. No new input modality for the hosted model (which also preserves RoboArm's REQUIRE_IMAGE_INPUT policy). |
| Scene-state representation to the LLM | Tool *receipts*: grounded region ids (S-labels) with masks overlaid on RGB, point measurements (P-labels) tied to the image, principal axes, TCP-to-surface lines, grasp schematics; plus a short decision note per call. | Persistent `S#` region ids drawn on annotated copies of the same RGB frames + a structured JSON receipt per object (§6.4). Ids in image and JSON are the same ids — the model can *see* the id it is about to name in `done`. |
| Grounding mechanism | `find_regions(text query)` → SAM 3 concept masks with persistent identifiers; model picks among candidates visually. `measure_depth(pixel)` → calibrated world point via intrinsics+extrinsics. `inspect_region(box)` refines; `check_region_view` cross-checks a region in a second camera by depth consistency. | `perceive(frame, query)` returns candidate regions the same way (text-prompted masks + ids); cross-view association replaces K1's single-session tracking check with RoboArm's two-camera geometry (§6.2). Pixel→world uses RoboArm's existing unprojection (kept, §8.1). |
| Loop/tool structure | Query tools and action tools are distinct; queries don't move the robot and can be chained. Motion granularity is adaptive: ≤3 cm/axis local corrections vs bounded absolute transits; every action reports achieved motion + residual error. Context: instruction + current evidence + last 8 text exchanges + previous decision's images; full history retrievable on demand. | RoboArm today has no intra-turn query step: one model call per turn, last-6 history text (`roboarm/intent.py:265-290`). v2 phases this: Phase 1 keeps one call/turn but pre-computes the receipt proactively; Phase 2 (owner decision D6) adds intra-turn query tools. The adaptive-granularity idea maps to a prompt/harness rule (local correction moves near grasp), not a new action kind in v2a. |
| Tracking/identity | TAPNext++ point anchors tracked across frames, lifted with current depth+pose; each anchor keeps its id and a live validity flag; uncertain correspondence invalidates the *current* measurement while the historical reference stays retrievable. Ablation: removing tracking is the largest LIBERO-PRO drop, and the useful component is the *automatic* anchor refresh between calls, not explicit track calls. | Tracker-owned ids with visible/occluded/stale states (R8); refresh happens automatically every turn inside `perceive`, not as a model tool call. Point-anchor tracking (TAP-class) is a Phase-2 candidate; v2a tracks at object level (§6.3). |
| Failure/retry handling | Completion claims are checked; a failed check returns feedback and execution continues within the step budget (1,200 steps in LIBERO-PRO). Residual bottleneck documented honestly: the agent sometimes sees a 6.7 cm residual error yet repeats local corrections instead of regrasping — measurement without recovery planning. | RoboArm already rejects invalid `done`, feeds the reason back, forces single-action recovery (`roboarm/harness.py:881-918`). v2 adds: `done`/grasp gated in code on fresh-visibility + uncertainty (R6), and change-detection receipts (R5) so "still adjusting" loops are visible as *no-change* turns. |
| Latency/cost | LIBERO-PRO: Gemini+K1 mean 5.16 min/episode (3.42 success-only), 34.9 calls/episode, 7.07 s mean request; model requests = 77% of episode time (Astra+K1: 83%, 7.31 min, 45.9 calls). Perception queries are 25.5% of decisions; motion 67.5%. | RoboArm's binding constraint is the hosted-model turn (60 s × 3 attempts policy in `roboarm/settings.py`), not local perception. v2 budget: local perception ≪ one model turn (target §6.6), and *fewer, richer* turns preferred over K1-style query chatter in v2a. |
| Evaluation | LIBERO-PRO primary: Gemini 16.7%→71.7%, Astra 63.3%→93.3% (60 matched configs; spatial gains largest, +45 pts for Astra). Transfer without fine-tuning: RoboSuite (3 arms), RoboTwin dual-arm, RoboCasa mobile. Real Piper arm: 8 of 9 concluded trials, 3 tasks. Student distillation (Qwen3.5-9B agent SFT) is beyond RoboArm's scope. | Evaluation *pattern* transfers (paired same-seed RGB-only vs perception-tools, per-suite breakdown, failure taxonomy); numbers do not transfer to RoboArm's sim/tasks and are not claimed to. |

#### Transferable mechanisms (the 3–5 the owner asked for)

1. **Perception as tools with receipts, not a fixed summary dump.** Evidence is queryable,
   bounded, and returned in the model's native modalities (image overlay + text numbers).
2. **Persistent ids drawn on the image.** The identifier the model must output is visually attached
   to the object it denotes (K1's S-labels; MOKA's marks, §3.2) — this removes the body-N
   translation step entirely.
3. **Automatic per-turn refresh of tracked anchors/objects with validity flags** — identity is a
   harness responsibility, not a model memory burden.
4. **Depth/geometry stays harness-side; the model never converts pixels to metres.** Measurements
   arrive as world-frame numbers tied to labelled image points.
5. **Completion/feedback symmetry:** every action (including `done`) returns achieved-vs-requested
   evidence the next turn can act on.

### 3.2 Adjacent systems (contrasts that sharpen the identification)

| System | Fetched | Perception really used | Why it is not the primary match (but what v2 still borrows) |
|---|---|---|---|
| **RoboHarness** — Qu et al., "RoboHarness: Minimal Coding Harness, General Robot Agents", arXiv:2610.14018 (<https://arxiv.org/abs/2610.14018>, <https://arxiv.org/html/2610.14018v3>) | The other literal "harness" paper: a *coding* agent (Claude Code/Codex-class) given a workspace of editable tools, sensor streams on disk, and freedom to write its own perceptors/controllers/IK. | RoboArm's agent is a hosted chat VLM returning bounded JSON actions per turn; it cannot write or edit tools. RoboHarness is the right contrast for a future coding-agent track, and its "sensor stream lives on disk / offload context" idea informs v2 logging (§8). K1's own related-work section makes the same cut: RoboHarness orchestrates at the coding-agent level, K1 queries perception step-by-step. |
| **Code as Policies** — Liang et al., arXiv:2209.07753 (<https://arxiv.org/abs/2209.07753>) | LLM writes Python policy code calling perception APIs (detectors) and control primitives; loops live *inside generated code*; LLM does not see images iteratively. Real robots, multiple platforms. | The historical origin of "perception functions as tools," and the design ancestor of K1's tools. Not the match because the loop owner is generated code, not the model's per-step decisions — RoboArm has no code-execution surface for the model. Borrowed: the API shapes (`find`, `measure`) as pure functions behind v2's provider interface. |
| **MOKA** — Liu et al., arXiv:2403.03174 (<https://arxiv.org/abs/2403.03174>) | GPT-4V sees mark-annotated RGB (candidate points/grids/labels from segmentation) and predicts point affordances + gripper orientation; motion primitives execute; tabletop tool-use/deformable/rearrangement tasks. | Closest sibling on *representation*: marks-on-image beat free-form pixel coordinates for grounding. Not the match because there is no persistent tracked scene state or query/receipt loop — each step is a fresh VQA. Borrowed: numbered marks + id-on-image convention (§6.5 coordinate decision). |
| **VoxPoser** — Huang et al., arXiv:2307.05973 (<https://arxiv.org/abs/2307.05973>); **Inner Monologue** — Huang et al., arXiv:2207.05608 (<https://arxiv.org/abs/2207.05608>) | VoxPoser: LLM code composes 3D voxel affordance/avoidance value maps from VLM+detector+depth, planner synthesizes trajectories, replans on perturbation. Inner Monologue: text-only LLM planner with natural-language scene/success feedback injected each step. | Both are ancestors of the closed-loop idea, neither has images+tools in the loop the way RoboArm/K1 do. Borrowed: Inner Monologue's lesson that *feedback text quality* bounds replanning (→ R5/R6 receipts); VoxPoser's maps are explicitly **not** adopted — a voxel dump violates R7 for a hosted chat model. |
| **VLA contrast (RT-2/OpenVLA class)** | Trained action-token policies; no harness, no tools, no receipts. `docs/PRIOR_ART_LEARNINGS.md` already records the naming lesson. | RoboArm is and remains an agentic harness, not a VLA. K1's student-distillation results are noted but out of scope: v2 changes perception, not the model class. |

Systems named in the tasking but **not fetched** in this pass (SayCan, ProgPrompt, ManipLLM,
VIMA, PaLM-E, Molmo/MolmoAct, LiP-LLM, GPT-4V-agent papers; RoboPoint *is* fetched, §4):
nothing in this design depends on them; they are not cited. *(Honesty note: presence in this list
is not evidence.)*

## 4. Modern perception components: assessment for this repo

All rows fetched; model sizes/licences were **not** in the fetched abstracts and are marked
*verify at spike* — no size is asserted anywhere in this document.

| Component | Fetched source | What it gives v2 | Fit / risk on this machine |
|---|---|---|---|
| **SAM 3** (Carion et al. 2025/26) | <https://arxiv.org/abs/2511.16719> — concept-prompted detection+segmentation+tracking in images/video; noun-phrase prompts ("yellow school bus"); presence head; SA-Co benchmark. This is the exact model behind K1's `find_regions`. | Primary candidate: text-prompted masks + ids from RGB only, matching K1's proven interface. | Newest/biggest risk: checkpoint size, licence, VRAM, and TinyRenderer-RGB quality all *unverified* — Phase-1 spike must measure them before defaulting (§11 D1). GPU here is ample (§5) if the model fits a laptop 16 GB card. |
| **Grounding DINO + SAM 2** | GDINO <https://arxiv.org/abs/2303.05499> (open-set detection from category names/referring expressions; boxes+scores); SAM 2 <https://arxiv.org/abs/2408.00714> (promptable image/video segmentation, streaming memory, real-time video processing). | Fallback tier: boxes from GDINO, masks from SAM 2 box/point prompts; SAM 2 video memory is a natural tracker substrate. Slightly more moving parts than SAM 3, more mature pieces. | Same spike obligations. Two-model latency adds up per turn (§6.6 budget covers both tiers). |
| **OWLv2** | <https://arxiv.org/abs/2306.09683> (scaling open-vocab detection; L/14 variant reported). | Box-only fast tier for CPU-ish demo fallback; no masks — masks would come from box-as-mask or SAM 2. | Weaker grounding for referring expressions than GDINO/SAM 3 *(inference from abstracts)*. Only a fallback. |
| **YOLO-World** | <https://arxiv.org/abs/2401.17270> (real-time open-vocab detection; 52 FPS on V100 reported for its LVIS config). | Fastest box tier; good when latency dominates and SAM-class masks are unaffordable. | Speed is its selling point; grounding precision on small/cluttered tabletop objects *unverified* for our renders — measure in spike. |
| **RoboPoint** (pointing VLM) | <https://arxiv.org/abs/2406.10721> (instruction-tuned to predict image keypoint affordances; beats GPT-4o/PIVOT by 21.8% affordance accuracy, 30.5% downstream success, per abstract). | Phase-2 option for grasp-point/part-point queries ("where to grasp the mug") as a *tool*, à la K1's grasp candidates without GraspGen. | Requires hosting a second VLM locally — cost/latency spike needed; not in v2a critical path. Molmo pointing is in the same class but was **not fetched**; not relied on. |
| **ByteTrack-class association** | <https://arxiv.org/abs/2110.06864> (two-stage association: high-score then low-score detections; identities via tracklets). | Association *discipline* for v2's tracker (don't throw away low-score detections at association time), adapted from 2D boxes to fused 3D estimates (§6.3). | The algorithm is cheap; the adaptation (3D gating) is ours to write and test with fakes. |
| **Depth Anything V2** (monocular depth) | <https://arxiv.org/abs/2406.09414> (25M–1.3B variants; metric fine-tunes; >10× faster than Stable-Diffusion-based models per abstract). | Only if depth is absent/invalid (real-camera path with RGB-only sensor, R11): relative depth for lifting *shape*, never trusted for metric grasp_z without calibration. | Not needed for either sim backend (both supply metric depth). Listed so the RGB-only decision (D2) has a concrete fallback. |

**Cross-cutting honesty caveat (inference, must be spiked):** published detectors are trained on
photographs; PyBullet TinyRenderer renders flat-shaded, textureless frames. Detector recall on
*our renders* — not benchmark AP — is the gating measurement for Phase 1. Coppelia's renderer may
differ; perception v2 is backend-neutral by contract, but per-backend detector scores must be
reported separately. Mitigations if sim renders underperform: textured/material-rich scene assets,
render-time noise/Lighting variation in test scenes, and keeping the oracle tier (§6.1) legal for
demos — never silent.

## 5. Environment facts (verified this pass, read-only)

- **GPU:** `nvidia-smi` → NVIDIA GeForce RTX 5080 Laptop GPU, 16303 MiB. Present and usable in
  principle; no detector has been run on it in this design pass.
- **Python deps:** `.venv/bin/python` is 3.12.15; `pip list` shows `numpy==2.6.0`, `pybullet==3.2.7`
  and system ROS packages — **no torch, ultralytics, transformers, or any perception stack
  installed** (grep over pip list: empty). `requirements.txt` is exactly numpy+pybullet.
- **Machine:** 24 threads (`nproc`), 30 GiB RAM total with only ~3 GiB available at check time
  (other agents/workloads resident) — memory headroom for a local detector must be budgeted
  against a busy machine, not an idle one.
- **Baseline behaviour:** `tests.test_perception` — 46 tests, OK in 1.6 s (headless DIRECT).
  CI (`.github/workflows/ci.yml`) installs only `requirements.txt` + coverage on a CPU runner:
  any weights/network dependency would break it. This drives R10 and the provider design (§6.1).
- **Hosted model path:** image input is mandatory (`REQUIRE_IMAGE_INPUT`, `roboarm/settings.py`);
  per-turn timeout policy is 60 s × 3 attempts. Local perception latency is therefore *not* the
  episode bottleneck unless it exceeds single-digit seconds per turn (K1's model requests consumed
  77–83% of episode time — the same shape here, *(inference)*).

## 6. Proposed architecture

### 6.0 Diagram-in-words

```
sim.capture()  ──► CameraFrame {rgb, depth_m, camera, auxiliary_frames=(wrist,)}
   (PyBullet or Coppelia; segmentation_ids carried but IGNORED by detector providers)
        │
        ▼
PerceptionSession.perceive(frame, query)          # stateful: owns tracker
   ├─ 1. Proposal provider  ── DetectorProvider.detect(rgb, prompts) -> regions[]
   │     tiers:  sam3 | groundingdino_sam2 | owl/yoloworld(boxes) | recorded | fake | oracle
   ├─ 2. Per-view lifting   ── robust unprojection of mask pixels (depth+calibration)
   │                           -> centre, AABB extents, top95, yaw-axis, uncertainties
   ├─ 3. Cross-view fusion  ── associate primary/wrist estimates by 3D proximity (Hungarian/greedy)
   ├─ 4. Tracking           ── associate fused estimates to tracks (ByteTrack-style 2-stage);
   │                           mint/retire S# ids; occluded tracks retained with age
   ├─ 5. Scene graph        ── pairwise relations (camera-frame left/right/behind, support,
   │                           containment-inferred), change diff since last turn
   └─ 6. Receipt            ── ObservationV2 {objects[ObjectEstimateV2], relations, changes,
                              annotated_frames, diagnostics{perception_mode, latency, scores}}
        │
        ▼
intent.choose_actions(task, ObservationV2, history)   # existing harness loop, new summary (§6.4)
        │
        ▼
harness executes; done verified against track→body association (scoring-side only, §7.3)
```

Frame sources are unchanged: the sim RGB-D renderer *is* the camera model
(`roboarm/camera.py:42-55`; Coppelia twin at `roboarm/coppelia_sim.py:1196-1211`). What changes is
who produces instance masks: a detector provider in v2, the renderer only in oracle mode.

### 6.1 Providers (the interface that keeps CI honest)

One protocol, five implementations, selected in `settings.py` (call-time resolved, like the
existing model/sim policies), recorded in every run manifest as `perception_mode`:

| Provider | Masks from | Used by | CI? |
|---|---|---|---|
| `sam3` (primary) | SAM 3 concept segmentation on RGB | Live local runs with GPU | No — opt-in extra |
| `groundingdino_sam2` (fallback) | GDINO boxes → SAM 2 masks | Live local runs | No — opt-in extra |
| `owl_yolo` (fast tier) | OWLv2/YOLO-World boxes (+box masks or SAM 2) | Latency-critical demos | No — opt-in extra |
| `recorded` | Recorded detection fixtures (JSON: boxes/masks/scores/prompts per frame) replayed deterministically | Characterisation tests, regression pins | **Yes** |
| `fake` | Scripted detections constructed in-test | Unit tests of lifting/tracking/summary | **Yes** |
| `oracle` | Renderer `segmentation_ids` (PyBullet body ids / Coppelia coded handles) | Scoring-side GT, parity repro, explicit demo flag only | Yes (labelled) |

Rules: (a) no provider imports torch/transformers/ultralytics at module import — real providers
lazy-import inside construction, mirroring the Coppelia lazy-import pattern
(`roboarm/backends.py:22-25`); (b) real-detector dependencies live in a separate
`requirements-perception.txt`, **never** added to `requirements.txt`; (c) the oracle provider is
the *only* consumer of `segmentation_ids` in the perception package after migration, and its use
is stamped into logs/reports (`perception_mode="oracle"`) so oracle-assisted numbers can never be
mistaken for detector numbers; (d) `fake`/`recorded`/`oracle` all emit the same `Region` type, so
everything downstream (lifting → tracking → receipt → prompt) is tested without weights.

### 6.2 Detection and per-view lifting

- **Prompts (`query`):** `perceive(frame, query)` takes `task_text` + optional focus phrases.
  Phase 1 prompt construction *(design decision)*: nouns/phrases extracted from the task string by
  a deterministic parser (no extra model call) **plus** a configurable generic prompt set
  (`"object"`, scene nouns from settings) so unnamed objects are still proposed. If the generic
  pass yields nothing, class-agnostic proposals (SAM "everything" mode / SAM 3 presence) retain
  regions as `label="unknown"` — R1's "never silently dropped."
- **Depth is for lifting only.** Masks come from RGB; depth (simulator metric, or Depth Anything
  metric fallback on a real RGB-only camera, D2) unprojects mask pixels to workspace cm with the
  existing inverse-projection math (kept, §8.1), hardened:
  - valid = finite, strictly inside (near, far) — existing rule kept;
  - outlier trim: points beyond median ± 3·MAD per axis dropped before statistics (new);
  - centre = median xy of inliers (existing) **plus** AABB centre from 5–95th percentile bounds;
    both reported, `centre_cm` = AABB centre when the mask is a full-object view, else median
    *(inference: reduces the audit's visible-surface bias for oblique wrist views; pinned by tests)*;
  - top = **95th-percentile z** above table (replaces max-z; audit §3.5 motivation);
  - yaw = principal axis of top-view inlier xy (PCA), reported with a `yaw_confident` flag false
    for near-square footprints (sign/axis ambiguity stated, not hidden);
  - uncertainties: `pose_uncertainty_cm` from inlier spread + view sliver factor; 
    `height_uncertainty_cm` from z-spread around top95. These are honest spreads, not calibrated
    probabilities — labelled as such in the schema (§7).
- **Dominant colour as attribute:** median RGB of mask → nearest of an *extended* colour-name list
  for display only (`color_attr`), never a gate. Novel colours become e.g. `color_attr="purple"`
  or `"unknown"` — the audit's mislabel-or-vanish behaviour is designed out.

### 6.3 Tracking, identity, and cross-view fusion

- A **`PerceptionSession`** (one per episode) replaces stateless `perceive()` (§7.2). It owns the
  tracker; `harness.run_episode` constructs one session per episode and calls it per turn
  (`roboarm/harness.py:829` seam).
- **Track ids:** `S1, S2, …` minted by the tracker, persistent for the episode, drawn on the
  annotated image (§6.5). No sim id (body/handle) is ever exposed to the model.
- **Association:** per-view estimates → fused estimate (3D distance gating between primary and
  wrist lifts of the same physical region; primary preferred when its geometry quality is high —
  the current healthy-primary rule at `roboarm/perception.py:180-208` generalised from pixel
  counts to geometry quality) → tracks, using ByteTrack-style two-stage matching (confident
  detections first, then low-score detections against remaining tracks) with 3D-distance + label
  agreement costs. Unmatched tracks become `occluded` (retained with last pose, age in turns,
  growing uncertainty); unmatched detections mint new tracks.
- **Visibility states:** `visible` (fresh this turn) / `occluded` (track alive, not seen this
  turn) / `stale` (age > configured turns, pose frozen and flagged). Only `visible` tracks may be
  grasp targets or `done` ids — enforced in harness validation, mirroring K1's invalidated-measurement
  semantics and reviving `docs/VISION_OCCLUSION_ARCHITECTURE.md` step 1.
- **Change detection:** session diffs consecutive fused sets: `appeared`, `moved {id, delta_cm}`,
  `disappeared`, `occluded_now` — emitted in the receipt (R5). Thresholds in settings (default
  move > 1 cm).

### 6.4 What the model receives (the receipt)

Per turn, in place of today's summary (`roboarm/intent.py:265-290`):

1. **Annotated RGB** (primary always; wrist when it contributed any fused estimate): clean image
   with `S#` label chips at region centroids + bbox outlines + a small north/`+y` arrow so
   image-left vs workspace direction is legible. Clean (unannotated) primary is also sent —
   overlays can occlude small objects (K1 overlays on the same views; MOKA marks). Default image
   budget: clean-primary + annotated-primary + clean-wrist (3 images); annotated wrist on demand
   in Phase 2. *(Token/latency cost is D5.)*
2. **Structured receipt (JSON):** per object — `id` (S#), `label` (open string or `"unknown"`),
   `label_score`, `color_attr`, `workspace_cm [x,y]`, `top_cm`, `height_cm` (top95-based),
   `size_cm [dx,dy]`, `yaw_deg|null`, `grasp_z_cm` (v2a only, cube-recipe retained for compat,
   §7.1), `pose_uncertainty_cm`, `visibility`, `last_seen_turns_ago`, `source_frame`,
   `geometry_valid`, plus image point `image_xy_1000 [u,v]` in the primary frame (see §6.5).
   Scene-level: `relations[]`, `changes[]`, counts by visibility, `perception_mode`, detector
   latency. Capped: unknowns beyond N=8 are summarised as a count *(inference: prompt-size guard)*.
3. **Prompt rules rewritten** around uncertainty (R6): do not grasp/done on `occluded`, 
   low `label_score`, or `pose_uncertainty_cm` above threshold — re-observe instead; ids must be
   `S#` from *this* receipt; the "use metric estimates, do not invent coordinates" rule stays
   (it is correct), but the trap the audit flagged — lock-in to an incomplete summary — is removed
   by `unknown` regions and change/occlusion vocabulary.

Actions are unchanged in shape for v2a (`move{x,y,z}`, `gripper`, `done{object_id:S#, goal_xy_cm}`),
so intent parsing, batching, recovery, and verification code paths survive; only the id namespace
and the `done`-visibility check change (§7.3).

### 6.5 Coordinate conventions the model uses — decision with evidence

| Convention | Evidence | Verdict |
|---|---|---|
| Free pixel coordinates from the VLM | MOKA's premise and RoboPoint's motivation: VLMs are imprecise at raw coordinates; RoboPoint needs instruction-tuning to point well. | **Rejected** as an action input in v2a. |
| Mark/region ids on the image (model answers with an id) | MOKA (marks → affordance points); K1 (S-labels picked visually). Both keep grounding in the image the model actually sees. | **Adopted primary.** Model references `S#`; harness owns all geometry. |
| Normalized image points (0–1000) | RoboPoint-style pointing; useful as a *checkable* reference tied to a region. | **Adopted secondary:** receipt includes each region's `image_xy_1000`; Phase-2 point queries answer in this space and the harness lifts. |
| Workspace cm (metric receipts) | K1 (`measure_depth` → world point; TCP-relative displacements); RoboArm actions are already workspace cm. | **Adopted for actions.** Model never converts; receipts carry cm + uncertainty. |

### 6.6 Latency/cost budget (targets, to be spiked — not measurements)

| Stage | Budget per turn | Basis |
|---|---|---|
| Detection (primary tier, 320×240 sim frames, RTX 5080) | ≤ 2 s both views | Must stay ≪ hosted-model turn (60 s policy) and ≪ K1's 7 s mean model request. If the spike exceeds budget, tier down (GDINO+SAM2-small / OWLv2) or run detection on primary only + wrist crops. |
| Lifting/fusion/tracking/annotation | ≤ 0.5 s | Pure numpy over ≤ ~10 regions/view; today's whole `perceive` is milliseconds. |
| Added model cost | +1 annotated image/turn | Vision-token cost confirmed at spike; D5 decides 3 vs 4 images. |
| CI cost | 0 s, 0 downloads | fake/recorded/oracle providers only (R10). |

### 6.7 Failure modes (designed-for, with receipts making them visible)

Hallucinated region → low `label_score` + model instructed not to grasp unknowns blindly; harness
`done` gate requires fresh visibility. Missed object → generic-prompt pass + `unknown` retention;
annotated-vs-clean image pair lets the model spot a missed object and (Phase 2) query it. Split/
merged masks → AABB/uncertainty spreads widen; relations flagged inferred. Depth noise → top95 +
MAD trim (§6.2). Detector failure on TinyRenderer frames → spike gate (§4 caveat); oracle tier is
the labelled fallback, never silent. Tracker swap in clutter → label+distance costs, identity-switch
metric in evaluation (§9).

## 7. Interface contract

### 7.1 New schema (additive, v2 object alongside v1 during migration)

```text
ObjectEstimateV2
  id: str                      # tracker-owned "S#", episode-persistent; NEVER a sim id
  label: str                   # open-vocab label, or "unknown"
  label_score: float           # detector/VLM score in [0,1]; 0 for oracle/fake unless supplied
  detector: str                # provider+masks source tag (diagnostics)
  color_attr: str | None       # display attribute only; never identity, never a gate
  workspace_cm: [x, y]         # fused centre (AABB centre preferring, §6.2), workspace cm
  top_cm: float                # 95th-percentile top above table
  height_cm: float             # top_cm - bottom_est (bottom = table unless support inferred)
  size_cm: [dx, dy]            # percentile AABB extents
  yaw_deg: float | None        # principal axis; None when footprint ~square / unreliable
  grasp_z_cm: float | None     # v2a compat only: grasp_z_for_height(height) for box-like labels;
                               # None for non-box/unknown (prompt must not invent it, §6.4)
  pose_uncertainty_cm: float   # spread-derived, documented as uncalibrated
  height_uncertainty_cm: float
  geometry_valid: bool         # successor of depth_valid (≥5 inliers, ≥50% valid depth, §6.2)
  visibility: "visible"|"occluded"|"stale"
  last_seen_turns_ago: int
  source_frame: "primary"|"wrist"|"fused"
  image_xy_1000: [u, v] | None # primary-frame normalized point (receipt reference, §6.5)
  bbox_px: [x0,y0,x1,y1] | None        # per contributing view (diagnostics, as today)
  visible_px: int; depth_valid_fraction: float; median_surface_cm: float | None  # kept diagnostics

RelationV2  {subject_id, predicate, object_id, frame, delta_cm?, confidence, inferred: bool}
            # predicates: left_of/right_of (camera u), behind/front_of (camera depth order),
            # near/far_of, on_top_of (support), inside (inferred containment)
ChangeV2    {kind: appeared|moved|disappeared|occluded_now, id, delta_cm?}

ObservationV2 { frame: CameraFrame,               # contract KEPT (§8.1)
                objects: tuple[ObjectEstimateV2],
                relations, changes,
                annotated_frames: tuple[AnnotatedFrame],  # rgb + overlays per view sent
                diagnostics: {perception_mode, detector_latency_s, prompt_set, region_count} }
```

Percentile-based `height_cm` changes numeric values vs the max-z v1 on identical scenes (by
design; audit §3.5). Fixtures that pin heights must be updated deliberately in the flip PR (§8.2),
and the intent summary keeps the field *name* so downstream consumers (`evaluation.py` scripted
baseline in oracle mode, benchmark adapters) keep working during migration.

### 7.2 API change

```text
# today:  perceive(frame) -> Observation                       (stateless function)
# v2:     session = PerceptionSession(provider=..., settings)  # one per episode
#         obs = session.perceive(frame, PerceptionQuery(task_text=..., focus=...))
```
`repo` note: the harness already constructs per-episode state around `sim.capture()`; adding a
session object there is a small, contained change. Tests that call `perceive()` directly
(`tests/test_perception.py`, 46 tests) migrate to a session with the `fake`/`oracle` provider —
most existing assertions (geometry semantics, fusion preference, emission floors) carry over
because lifting math is kept (§8.1) with percentile/MAD changes explicitly re-pinned.

### 7.3 Consumers and compatibility

| Consumer | Today | v2 |
|---|---|---|
| Model summary (`intent.py`) | `id=body-N`, `color`, `segmentation_id`, pixel-count confidence | `id=S#`, `label`, `label_score`, uncertainty/visibility (§6.4). `segmentation_id` and palette colour **removed** from the model API. |
| `done` verification (`harness.py:890`) | expects `body-{body_id}` | Model claims `S#`; harness resolves S#→sim body via a **scoring-side association** (3D proximity / mask overlap vs oracle seg for that turn — scoring code may use GT, the model never sees it) and verifies placement as today. Unresolvable S# ⇒ rejected claim with reason, episode continues. |
| Scripted baseline (`evaluation.py:95`) | matches `segmentation_id == body_id` | Two labelled variants: `oracle` (current behaviour, for parity repro) and detector-track (honest number). Reports must state which ran. |
| Run logging | observation payloads with v1 fields | Categories kept (§8.1); payload gains `perception_mode`, per-object V2 fields, detector latency. Old logs remain readable (additive). |
| Evaluation reports / manifest | sim backend+version recorded | Add `perception_mode` (+ detector id when real) alongside simulator metadata (`roboarm/backends.py` keys pattern). |

## 8. Migration plan

### 8.1 Keep / delete

**Keep:** `CameraFrame` array contract (`roboarm/types.py:59-67`) incl. carrying
`segmentation_ids` for the oracle/scoring side; multi-view estimate-then-fuse structure; unprojection
math; per-frame diagnostic fields (visible_px, bbox, depth fraction, median surface); harness loop,
rejection/recovery, physics verifier; run-logging categories; `grasp_z_for_height` as a *labelled
compat helper* for box-like objects in v2a (removal is a later decision once grasp candidates exist).

**Delete (staged, §8.2):** `COLORS` palette gate and `COLOR_MATCH_MAX_SQDIST` from perception
(`constants.py` keeps the tuples for *sim spawning* — perception must stop importing scene
materials, audit §5); `Color = Literal[4]` as object identity; seg-id grouping as identity;
`body-N`/`segmentation_id` in the model API; coded-handle label mapping as a perception input
(Coppelia `instance_colors` becomes scoring-side only; the `types.py:53-55` palette validation is
relaxed/deprecated); max-z height; pixel-count confidence; scripted-baseline GT-id matching in the
honest (non-oracle) track.

### 8.2 Phases (each lands as its own PR through the AGENTS.md review loop)

| Phase | Content | Default changes | Tests/fixtures that pin it | Effort/risk *(estimate)* |
|---|---|---|---|---|
| **P0 — Schema & providers** | `ObjectEstimateV2`/`ObservationV2`, `DetectorProvider` protocol, `fake`+`oracle` providers, `PerceptionSession` skeleton with oracle masks feeding existing lifting (percentile top + MAD trim behind the new schema). v1 path untouched. | None (additive) | New unit tests (fake provider) for schema/tracker/lifting; existing 46 perception tests still green on v1. | 3–5 days. Low risk: no behaviour change. |
| **P1 — Detector receipt (opt-in)** | `recorded` provider + real tier (SAM 3 first choice, GDINO+SAM2 fallback) behind settings flag; annotated-frame renderer; intent summary v2 + prompt rewrite; harness done-resolution via scoring-side association; run-logging/manifest fields. Spike gate: detector recall/latency on TinyRenderer frames must pass §9 detector metrics before P1 merges as *available* (merge is still fine behind flag-off if spike fails — decision D1). | `perception_mode` default stays `oracle` until P2 | Recorded-fixture tests (deterministic detector replay); novel-colour/texture/shape probe scenes from the audit (§9) as tests; intent summary snapshot tests. | 1–2 weeks. **Highest risk phase** (sim-render detector quality, checkpoint size/licence, latency). |
| **P2 — Flip default** | Settings default `perception_mode=sam3` (or winning tier); oracle demoted to explicit flag; palette gate deleted; `perceive()` v1 removed; Coppelia path verified detector-only (its `capture()` already returns pixel-aligned RGB/depth, `coppelia_sim.py:1196-1211` — seg becomes scoring-only; `instance_colors` no longer feeds perception). Parity fixtures: **no regeneration expected** if parity replay pins oracle mode (§8.3) — regenerated only if the flip PR deliberately changes scripted-baseline inputs, with the diff quoted per AGENTS.md. | Detector default | Full suite + parity gate in oracle-pinned mode; new detector-mode characterisation (recorded, not CI-live). | 2–4 days. Medium risk: prompt behaviour shift for live model. |
| **P3 — Query tools & parts (K1-faithful)** | Intra-turn tools: `find_regions`, `inspect_region`, `measure_depth(point)`, optional grasp-point/part queries (RoboPoint-class or SAM part prompts); model may query before acting. Requires harness/intent loop change (multi-step per turn) — separate design review. | Opt-in per episode config | Fake-provider tool-loop tests; recorded tool traces. | 1–2 weeks. Medium-high risk: turn-budget/latency model changes. |
| **P4 — Evaluation campaign** | §9 metrics at scale + paired live A/B (oracle vs detector, same seeds/models), cost/success reporting. | — | Campaign artifacts, not CI. | 3–5 days + live-model cost. |

### 8.3 Parity & Coppelia impact (checked in this pass)

- **Parity fixtures** (`tests/fixtures/parity/*.json`, PR #75 Coppelia merge lineage): traces record
  *actions and sim object states* keyed by sim `object_id` (`roboarm/parity.py:33-34,641-673`), not
  perception estimates. The coupling is indirect, through the scripted baseline's `perceive()` call
  (`roboarm/evaluation.py:94-95`). Pinning parity replay to `perception_mode="oracle"` isolates
  fixtures from the P2 flip; detector-mode parity is a separate, recorded characterisation. If a
  flip PR ever needs regeneration, AGENTS.md rules apply (`--variation-cm 2`, quote the diff).
- **Coppelia (PR #75):** `CoppeliaTableSim.capture()` returns the same `CameraFrame` contract
  (RGB + metric depth + coded-handle seg, wrist as auxiliary). Perception v2 consumes only
  rgb/depth/`CameraInfo` from it — backend-neutral by construction (R9), with per-backend detector
  scores reported separately (§4 caveat). The coded-handle pass keeps serving scoring/parity.

## 9. Evaluation plan for perception itself

**Stage A — no live LLM (CI-shaped, deterministic):**
1. *Detection/grounding vs oracle (scoring-side):* on the seven catalog scenarios + audit probe
   scenes (novel colours, two-tone, sphere, touching pairs), match detector regions to oracle
   bodies by mask IoU (scoring uses GT; perception never does). Report recall/precision per slice,
   centre error (cm), top-height error, identity switches/episode.
2. *Noise robustness:* injected depth noise σ ∈ {0, 0.5, 1, 2} cm on recorded frames — top95 must
   degrade gracefully where max-z failed (audit §3.5 numbers are the acceptance bar).
3. *Referring expressions:* synthetic scenes ("mug behind the book" analogues with cubes/meshes)
   scored by resolved S# correctness.
4. *Recorded replay:* `recorded` provider fixtures pin end-to-end receipt JSON.

**Stage B — scripted agent (deterministic, no LLM cost):** detector-mode scripted baseline
(target resolved via receipt + scoring association) on catalog seeds; success delta vs oracle mode.

**Stage C — live agent (paired, costly, last):** same seeds/models, `perception_mode ∈ {oracle,
detector}` arms; report success with denominators, turns, wall time, detector latency share, and
`perception_mode` in every artifact. No ranking claims from single episodes (AGENTS.md/PRIOR_ART).

Novel-object/texture/shape slices need scene content the current sims lack (only `COLORS` boxes,
`roboarm/sim.py` `_make_box`; Coppelia cuboids). Stage A probes can recolour/reshape spawned
bodies in tests (audit-probe style); richer assets (meshes/textures) are a separate sim-content
decision (D8), not a perception prerequisite.

## 10. Risks

| Risk | Impact | Mitigation in design |
|---|---|---|
| Detectors fail on flat TinyRenderer RGB (photo-trained models) | P1 spike fails; v2a undemonstratable on PyBullet | Spike gate before flip; recorded/oracle tiers keep suite green; textured assets + Coppelia scores as alternate evidence; never silently fall back to oracle inside a "detector" run (§6.1 rule c). |
| Checkpoint size/licence/VRAM unknown (SAM 3 / GDINO) | Cannot default, or licence forbids use | *Verify at spike* — nothing asserted here; tiered fallback (OWLv2/YOLO-World) if primary is unusable. |
| Hallucinated detection → bad `grasp_z`/done | False grasps, false completions | `geometry_valid`+visibility gates in harness code (not prompt-only); `grasp_z_cm=None` for unknown/non-box; done requires fresh visible S# resolved scoring-side. |
| GPU nondeterminism breaks replay | Flaky characterisation | CI never runs real detectors; recorded fixtures pin behaviour; live runs log detector id + latency. |
| 27 GiB-resident machine: local detector OOM/slowdown | Demo stalls | Latency budget §6.6 with tier-down path; detector runs once per turn, not per retry. |
| Coverage floor (85%, CI) pressured by untestable real-provider code | Red CI | Real providers lazy/thin; all shared logic covered via fake/recorded/oracle (§6.1). If needed, `# pragma: no cover` on the thin adapter with justification in that PR — owner-visible decision, not silent. |
| Prompt regression on live model at flip | Success drop worse than perception gain | P2 flip gated on Stage-B/C evidence; prompt diff reviewed as its own change. |

## 11. Open decisions for the owner

Recommendations are the design's; each is yours to override.

- **D1 — Detector tier.** *Recommend:* spike SAM 3 first (K1-proven interface); fallback
  Grounding DINO + SAM 2; OWLv2/YOLO-World only as fast tier. Decision needed after spike reports
  size/licence/VRAM/recall-on-renders (all currently unverified).
- **D2 — RGB-only detection + depth lifting** *(recommended)* vs depth-estimation reliance when
  depth is invalid/absent. Sim backends both give metric depth; Depth Anything V2 is the named
  fallback for a future RGB-only real camera, never trusted metrically without calibration.
- **D3 — Oracle mode retention.** *Recommend:* retain as explicitly-flagged `perception_mode=
  "oracle"` for parity repro/scoring/demo, stamped in every artifact; never the silent default
  after P2. (If you want it deleted outright, P2 grows: parity repro loses its pin.)
- **D4 — Identity persistence across occlusion.** *Recommend:* retain occluded tracks for the
  episode (age + uncertainty grow; >3 unseen turns ⇒ `stale`, still listed, never graspable).
  Alternative: expire after N turns (configurable either way).
- **D5 — Annotated-image budget.** *Recommend:* 3 images/turn default (clean primary, annotated
  primary, clean wrist). 4 (both annotated) costs vision tokens every turn; Phase-2 query tools
  can request annotated wrist on demand.
- **D6 — Intra-turn query tools now or Phase 3?** *Recommend:* Phase 3 (P3). v2a's proactive
  receipt fits the existing harness loop with no loop redesign; K1-faithful querying is the
  follow-up once receipts prove out.
- **D7 — Parts & grasp candidates scope.** *Recommend:* defer (no GraspGen-class proposer, no
  part segmentation in v2a); `yaw`/size/`unknown` cover the intelligence tasks in §2. Part-prompted
  masks are the cheapest Phase-3 addition.
- **D8 — Scene content for genuine tasks.** Perception v2 can detect novel objects, but current
  sims only spawn palette boxes. *Recommend:* test-probe scenes (recolour/shape) for Stage A now;
  mesh/texture asset work as its own proposal tied to scenario design.
- **D9 — Track id style.** `S1…` (K1 convention, recommended) vs `obj-1`. Cosmetic; affects
  prompt text and log greppability only.

## 12. References (only sources fetched in this pass)

**Primary / adjacent systems**
- Li et al., *Robo-Harness K1: Harnessing Robot-Use Agents via Perception Augmentation* (2026), arXiv:2609.29389 — <https://arxiv.org/abs/2609.29389>, <https://arxiv.org/html/2609.29389v2>
- Qu et al., *RoboHarness: Minimal Coding Harness, General Robot Agents* (2026), arXiv:2610.14018 — <https://arxiv.org/abs/2610.14018>, <https://arxiv.org/html/2610.14018v3>
- Liang et al., *Code as Policies: Language Model Programs for Embodied Control* (2023), arXiv:2209.07753 — <https://arxiv.org/abs/2209.07753>
- Liu et al., *MOKA: Open-World Robotic Manipulation through Mark-Based Visual Prompting* (2024), arXiv:2403.03174 — <https://arxiv.org/abs/2403.03174>
- Huang et al., *VoxPoser: Composable 3D Value Maps for Robotic Manipulation with Language Models* (2023), arXiv:2307.05973 — <https://arxiv.org/abs/2307.05973>
- Huang et al., *Inner Monologue: Embodied Reasoning through Planning with Language Models* (2022/23), arXiv:2207.05608 — <https://arxiv.org/abs/2207.05608>

**Perception components**
- Carion et al., *SAM 3: Segment Anything with Concepts* (2025/26), arXiv:2511.16719 — <https://arxiv.org/abs/2511.16719>
- Liu et al., *Grounding DINO: Marrying DINO with Grounded Pre-Training for Open-Set Object Detection* (2023/24), arXiv:2303.05499 — <https://arxiv.org/abs/2303.05499>
- Ravi et al., *SAM 2: Segment Anything in Images and Videos* (2024), arXiv:2408.00714 — <https://arxiv.org/abs/2408.00714>
- Minderer et al., *Scaling Open-Vocabulary Object Detection* (OWLv2) (2023/24), arXiv:2306.09683 — <https://arxiv.org/abs/2306.09683>
- Cheng et al., *YOLO-World: Real-Time Open-Vocabulary Object Detection* (2024), arXiv:2401.17270 — <https://arxiv.org/abs/2401.17270>
- Yuan et al., *RoboPoint: A Vision-Language Model for Spatial Affordance Prediction for Robotics* (2024), arXiv:2406.10721 — <https://arxiv.org/abs/2406.10721>
- Zhang et al., *ByteTrack: Multi-Object Tracking by Associating Every Detection Box* (2022), arXiv:2110.06864 — <https://arxiv.org/abs/2110.06864>
- Yang et al., *Depth Anything V2* (2024), arXiv:2406.09414 — <https://arxiv.org/abs/2406.09414>

**Local (in-repo)**
- Perception audit, 2027-01-02: `artifacts/perception-audit-2027-01-02/REPORT.md` (gitignored)
- `docs/VISION_OCCLUSION_ARCHITECTURE.md`, `docs/PRIOR_ART_LEARNINGS.md`
- Code at `00692b2`: `roboarm/{perception,types,camera,intent,harness,evaluation,constants,settings,backends,coppelia_sim}.py`, `.github/workflows/ci.yml`
