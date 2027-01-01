# Audit 01 — Simulation + Camera + Perception

- **Area:** `roboarm/sim.py`, `roboarm/camera.py`, `roboarm/perception.py`, `roboarm/types.py`,
  `roboarm/scenarios.py`, `roboarm/verification.py`, `roboarm/evaluation.py` (sim-side parts);
  `roboarm/harness.py` fingertip diagnostics only (explicitly tasked).
- **Base commit:** `84d835d` (master, "Add per-run artifact logging for model episodes (#7)")
- **Date:** 2027-01-01
- **Branch:** `agent/repo-audit-2027-01-01` (this file uncommitted by design; parent collates)
- **Lenses:** implementation correctness, architecture/boundaries, production-readiness/determinism,
  docs-sync. Method per `.opencode/skills/code-review/SKILL.md`: whole files read, claims re-measured,
  counter-probes attempted before grading BLOCKING.
- **Verdict:** mergeable-after-fixes analogue — 2 BLOCKING defects on the grasp path (one confirmed
  by execution, one by trace), 10 MINOR, 2 RESIDUAL groupings. No ground-truth leak into perception.

## Checks run (executed, exact)

Interpreter: `/home/archit-gore/projects/robo-arm/.venv/bin/python`, cwd `/tmp/opencode/robo-arm-audit`.

- Full suite: `/home/archit-gore/projects/robo-arm/.venv/bin/python -m unittest discover -s tests`
  → exit 0, `Ran 113 tests in 4.993s`, `OK`. (Includes `tests/test_simulation.py`,
  `tests/test_safety_verification.py`.)
- Coverage: **not run** — `coverage` is not installed in the main venv (`No module named coverage`);
  the 80% CI floor result for this area is `UNKNOWN` locally.
- Probes (throwaway, in `/tmp/opencode/probe_sim_audit.py` and `/tmp/opencode/probe2.py`, not committed):
  1. fingertip AABB vs joint origins at z = 5, 6, 8, 9, 10, 0 over a 5 cm cube;
  2. perception collapse replay (two_object_sort blue, staged descent z 20→5, primary+wrist px,
     perceived vs true pose);
  3. segmentation-gate margins wrong (background/robot/table/object instances, median RGB, sqdist);
  4. straight-down orientation error: sequential grid + isolated staged/direct/overhead protocols at
     centre, edges, corners and catalog poses;
  5. perceived heights/widths for all 24 catalog objects (seed 17, variation 3);
  6. scenario-generation search (seeds 0–299/500, variation 6): edge margins, overlaps, goal occupancy;
  7. double gripper-close orphan-constraint repro (grasp → lift → close again → open → move away);
  8. scripted catalog `run_catalog(seed=0, variation_cm=0)`;
  9. overlapping-spawn physics (occluded_pair seed 11, variation 6, 300 steps);
  10. non-finger-contact grasp attempt (closed-finger descents offset 7/9/11 cm from a tall cube) —
     inconclusive, see B2.
- Diagnosis cross-check: `artifacts/diagnosis-2027-01-01/REPORT.md` claims (fingertip +2.67/+3.67 cm,
  208→0 px collapse, sliver offsets) independently reproduced — see findings M3/M8/M1.

## BLOCKING

### B1. Second gripper-close orphans the first grasp constraint; `open` clears `held` while the object stays attached — and the verifier then reports "released"
- **Severity/confidence:** BLOCKING · confirmed (executed probe).
- **Location:** `roboarm/sim.py:183-185` (constraint creation), `roboarm/sim.py:187-190` (release),
  consequence at `roboarm/verification.py:37`.
- **Evidence:** each successful close executes
  `self._grasp_constraint = p.createConstraint(...)` with no prior removal. Probe transcript:
  grasp blue (constraint=1) → lift → second `closed` accepted (constraint=2) → `open` accepted,
  `held=None`, `_grasp_constraint=None` → move away: blue body moved **20.5 cm** with the EE.
  The orphan constraint #1 is still active; nothing in the sim can remove it except creating more.
- **Consequence:** `held`/`_grasp_constraint` flags lie after any double-close (reachable by a model
  re-issuing `closed`, or a batched plan). Worse, `verify_placement` derives
  `released = sim.held is None and sim._grasp_constraint is None` (`verification.py:37`), so an
  object still glued to the hand can be verified "released" and "placed" if the hand is at the goal.
  This corrupts the episode oracle, not just the visuals.
- **Fix direction (no code):** remove any existing constraint before creating a new one (or reject
  `closed` while already holding); make release clear *all* grasp constraints; regression test:
  double-close → open → object must not follow EE and verifier must agree.
- **Issue:** #16 https://github.com/architgore050/robo-arm/issues/16

#### Solution (architect, 2027-01-01) — group G1

Reject a gripper-close while already holding (before any contact query or mutation), track the single grasp constraint through an explicit release helper, and only then create a new constraint — so `open` always clears the lease the verifier reads. The double-close regression sequence (grasp, lift, close again, open, move away) is pinned end-to-end. [full solution](solutions/16.md). Lands first in two-PR group G1; read solutions/17.md (same grasp block) before implementing.

### B2. Grasp acceptance accepts contact from any robot link and picks the first touching object
- **Severity/confidence:** BLOCKING · confirmed by trace (normal finger-path contacts verified by
  execution; a synthetic non-finger contact could not be constructed — see below).
- **Location:** `roboarm/sim.py:170-185`.
- **Evidence:**
  ```python
  contacts = p.getContactPoints(bodyA=self.robot, ...)
  touching = {c[2] for c in contacts if c[2] in self.body_colors}   # link index c[3] ignored
  self.held = next((o for o in self.objects if o.body_id in touching), None)
  ```
  Any link (forearm, wrist, hand body) brushing a cube qualifies as a "grasp"; the fixed constraint
  is then created against EE link 11 with the relative transform at that instant, so the cube is
  rigidly carried from wherever it was touched, even if the fingers are empty or around another
  object. If two cubes touch the robot, `held` is the first in `self.objects` order, not the
  centred/contacted one. Probe of the normal path shows contacts `(body 3, links 9, 10)` — fingers
  only — so the happy path is sound; three offset closed-finger descents (7/9/11 cm from a tall
  cube) produced no contact at all, which neither confirms nor refutes the non-finger path.
- **Consequence:** simulator-reported grasp success (and every downstream success metric) can be
  produced by an accidental arm brush, with the constraint teleporting the object to the hand.
  The sim is the task oracle; false-positive grasps invalidate evaluation accounting.
- **Fix direction:** require contact on finger links 9/10 (ideally both fingers, with contact points
  between the jaws), select the held object from those contacts deterministically, reject otherwise.
- **Issue:** #17 https://github.com/architgore050/robo-arm/issues/17

#### Solution (architect, 2027-01-01) — group G1

Require both finger links (9 and 10) to contact one single object, selected deterministically, and reject link-8-only or multi-object-ambiguous closes with `held` left untouched. A rejected close creates no constraint and clears nothing, which also removes the latent held-clearing lie in the old failure path. [full solution](solutions/17.md). Same PR as #16; the combined grasp ordering is specified in ORCHESTRATION.md §2.

## MINOR

### M1. Close-approach perception collapse: targets vanish at <5 px, slivers report biased pose/height, wrist frame is never perceived
- **Severity/confidence:** MINOR · confirmed (executed probe; reproduces diagnosis H3 numbers).
- **Location:** `roboarm/perception.py:32` (`count < 5: continue`), `:44-51` (median-of-visible
  reported as centre/height); callers `roboarm/evaluation.py:66`, harness (`perceive(sim.capture())`
  primary only, never `auxiliary_frames`).
- **Evidence:** two_object_sort blue at true (28, 18, h5.0), staged descent at true xy:

  | stage | primary seg px | perceived estimate | wrist seg px |
  |---|---|---|---|
  | initial | 208 | (28.3, 18.6, h5.0, w5.22, conf 1.0) | 375 |
  | z20 overhead | 17 | (30.6, 19.7, h5.0, w0.75, conf 0.57) | 1179 |
  | z15 | 11 | (30.6, 20.5, h5.0, w0.75, conf 0.37) | 1996 |
  | z10 | 7 | (30.6, 20.7, **h3.53**, w0.76, conf 0.23) | 3424 |
  | z8 | 5 | (30.6, 20.7, h3.53, conf 0.17) | 3834 |
  | z5 | 3 | **absent** | 4570 |

  Sliver xy is off by (+2.6, +2.7) cm, height corrupts 5.0→3.53, yet an estimate with
  `depth_valid=True` is still emitted until the hard <5 px cliff makes the object silently absent.
  No visibility/occluded flag, no pixel count, no last-pose tracking exists to signal "hidden".
- **Consequence:** at exactly grasp depth the structured observation is absent or actively wrong
  (a model adopting sliver xy centres ~3.4 cm off — the Run 2 failure in the diagnosis report),
  while a perfectly legible wrist view (4570 px) contributes only an unquantified RGB image.
- **Fix direction:** report visible-pixel count / visible fraction and an occluded state instead of
  dropping or silently degrading; suppress or flag estimates below a visible-fraction threshold;
  consider wrist-frame estimation or last-pose tracking with age/uncertainty (options already
  sketched in `docs/VISION_OCCLUSION_ARCHITECTURE.md:32-36`).
- **Issue:** #18 https://github.com/architgore050/robo-arm/issues/18

#### Solution (architect, 2027-01-01) — group G23

Add nine synthetic tests pinning each healthy-primary fusion term independently (≥100px sliver vs larger/smaller wrist, `depth_valid=False` primary vs larger wrist, exactly-100px win, two-aux tie), each constructed to fail the branch if its term is dropped. Tests-only; assertions use only fields #19 freezes. [full solution](solutions/87.md). Individual PR before G2 — must read solutions/19.md §7 (contract: G2 keeps these pins green unmodified).

### M2. Estimate semantics are misleading: height = median surface z, width = visible bbox, confidence saturates at 30 px, `depth_valid` hardcoded, dead `<0` guard
- **Severity/confidence:** MINOR · confirmed (probe + trace).
- **Location:** `roboarm/perception.py:23-51`.
- **Evidence:**
  - `height_cm` (`:47`) is the median z of *visible surface points* minus table. It equals true
    height only when the top face dominates the visible pixels: probe of all 24 catalog objects at
    initial view shows error 0.00 cm (top-face majority), but the M1 sliver shows 3.53 vs true 5.0.
    The name invites use as "object height" (the scripted baseline does: `evaluation.py:73`).
  - `width_cm` (`:49`) is the visible pixel-bbox width scaled by median depth: probe values
    4.78–6.72 cm for true 5.0 cm footprints (up to +34%, perspective side faces included).
  - `confidence = min(1.0, count/30)` (`:51`) saturates at 30 valid px — ~14% of a fully visible
    208 px cube — so a mostly-occluded object still reports confidence 1.0 until very late.
  - `depth_valid=True` is hardcoded (`:51`) for every emitted estimate; objects whose depth is
    entirely invalid are dropped at `:30-33` rather than reported with `depth_valid=False`, so the
    field carries no information (sole consumer pattern `intent.py:76` filters on it).
  - `body_id < 0` guard (`:27-28`) is dead: `instances = seg & ((1<<24)-1)` (`:23`) is never
    negative (a −1 background would map to 16777215; the tiny renderer actually emits 0, probe seg
    uniques `[0 1 2 3 4 16777218]`). Depth clamped at exactly `far` also passes `:30` as valid.
- **Consequence:** consumers (model prompt, scripted baseline) over-trust degraded estimates;
  `height_cm`/`width_cm`/`confidence` do not mean what their names say at partial visibility.
- **Fix direction:** derive top-height (e.g. high percentile of surface z) and document bbox width
  as visible-extent; base confidence on visible fraction; emit invalid-depth objects with
  `depth_valid=False`; delete the dead guard.
- **Issue:** #19 https://github.com/architgore050/robo-arm/issues/19

#### Solution (architect, 2027-01-01) — group G2

Redefine `height_cm` as the visible top (max-z) and `width_cm` as the world-span horizontal extent, emit flagged sub-5px estimates instead of dropping them, and centralise `grasp_z_cm = max(height, height/2+3.1)` in one shared helper used by intent and the scripted baseline. The model summary gains `source_frame`/`visible_px`/`depth_valid_fraction`/`median_surface_cm` so sliver estimates are recognisable as unreliable. [full solution](solutions/19.md). Combined PR with #78 (G2) after G1b; must read solutions/78.md and solutions/24.md (prompt version chain in ORCHESTRATION.md §3).

### M3. `z_cm` contract: EE sits at z−2, true fingertips at z−3.1; README calls z "above the table"; no fingertip/table guard
- **Severity/confidence:** MINOR · confirmed (executed probe; reproduces diagnosis fingertip numbers
  exactly). Docs-sync + robustness.
- **Location:** `roboarm/sim.py:150-152`, `roboarm/sim.py:147` (bounds allow z=0), `README.md:83`.
- **Evidence:** probe centred over a 5 cm cube (fresh sim, staged 15→z):

  | z_cmd | EE above table | finger joint origins (links 9/10) | true tip (AABB low) | tip vs cube top (5 cm) |
  |---|---|---|---|---|
  | 5 | 3.00 | 7.66 | 1.88 | 3.12 below |
  | 6 | 4.00 | 8.66 | 2.88 | 2.12 below |
  | 8 | 6.00 | 10.66 | 4.88 | 0.12 below |
  | 9 | 7.00 | 11.66 | 5.88 | 0.88 above |
  | 10 | 8.00 | 12.66 | 6.88 | 1.88 above |
  | 0 | (rejected, EE err 3.1 cm) | 5.26/5.38 | **−0.63/−0.47** | tips driven through table, table contacts recorded |

  So tips straddle a cube of height h only when roughly `3.1 < z_cm < h+3.1`; closing at z≥9 over a
  5 cm cube closes in air (the owner's symptom). `execute` has no fingertip/table guard — the z=0
  attempt physically penetrates before position-error rejection. For 3 cm cubes the scripted
  `z = height_cm` puts tips below table level. README.md:83 ("command Z from 0 to 30 cm above the
  table") never states the −2 cm EE offset or −3.1 cm tip offset; the sim comment at
  `sim.py:150-152` is the only place, and it is not model-/user-facing contract text.
- **Consequence:** any consumer reasoning "z = height above table" misjudges grasp depth by ~3 cm —
  the difference between straddling and closing above the object.
- **Fix direction:** state EE/tip offsets in README/prompt contract wherever `z_cm` is specified;
  consider the pre-step fingertip-AABB guard recommended in
  `docs/APPROACH_AND_WRIST_ANGLE_CONTROL.md:177`.
- **Issue:** #20 https://github.com/architgore050/robo-arm/issues/20

#### Solution (architect, 2027-01-01) — group G1

Add a destination-pose fingertip-AABB/table guard evaluated on the IK candidate before any motor command or physics step, rejecting moves whose predicted tips would go below the table top (0.2 cm threshold, joint state restored bit-identical on rejection). README is corrected to state EE at z−2 and tips at ~z−3.1. [full solution](solutions/20.md). Implemented inside #24’s rounds loop in the same G1b PR — must read solutions/24.md and solutions/28.md; standalone-guard framing is superseded (ORCHESTRATION.md §2).

### M4. Scenario jitter: "7 cm edge margin" docstring claim is false; variation ≤6 cm spawns interpenetrating cubes and can place an object on the goal
- **Severity/confidence:** MINOR · confirmed (executed search + physics probe).
- **Location:** `roboarm/scenarios.py:56-76` (esp. :59-72, goal comment :74).
- **Evidence:** `make_scenario` applies `uniform(-variation_cm, +variation_cm)` with no clamping,
  contradicting the docstring "Jitter stays inside the workspace with a 7 cm edge margin."
  Search over seeds 0–299 × 7 scenarios at variation 6: **437** object instances with edge margin
  <7 cm; centre-distance overlaps (<5 cm for 5×5 cm footprints) e.g. occluded_pair seed 11:
  blue (32.80, 35.44) / yellow (34.22, 34.75) = 1.58 cm apart. Physics probe: after settling the
  cubes sit at (30.51, 35.6) / (36.52, 34.59) — solver-populated ~2.3 cm from spawn spec, so the
  placed scene silently differs from the Scenario record. Goal: in edge_to_edge at variation 6 the
  blue cube lands within 6 cm of the fixed goal (54, 8) in **138/500** seeds (seed 3: 0.85 cm),
  contradicting "Deliberately use an unoccupied drop zone" (`scenarios.py:74`).
- **Consequence:** benchmark scenes at nonzero variation may not be the scenes the catalog claims;
  overlap-pop makes initial positions build-dependent in spirit (deterministic per build, but
  unfaithful), and a "place at goal" task can start with the goal occupied.
- **Fix direction:** clamp jitter to the stated margin, resample/reject overlapping or
  goal-adjacent placements (or per-scenario variation bounds), or correct the docstring/comment.
- **Issue:** #21 https://github.com/architgore050/robo-arm/issues/21

#### Solution (architect, 2027-01-01) — group G10

Keep the existing RNG stream, clamp jittered centres to the stated 7 cm edge margin, and deterministically resample/shrink whole scenes that would interpenetrate or occupy the fixed goal footprint. Variation 0 stays byte-identical to the authored layouts, so seeded baselines do not churn. [full solution](solutions/21.md). Lands after #22 (derive bounds from constants.py — read solutions/22.md); same writer as #23 next.

### M5. Table/workspace constants duplicated across camera/sim/scenarios/verification; render-colour calibration hand-synced
- **Severity/confidence:** MINOR · traced (+ margins measured).
- **Location:** `roboarm/camera.py:19` (`0.625`, `(0.15, -0.3)`), `roboarm/sim.py:34,93,152`,
  `roboarm/scenarios.py:96`, `roboarm/verification.py:35`; colour tuples `roboarm/sim.py:11-16` vs
  gate `roboarm/perception.py:25,37-41`.
- **Evidence:** `TableSim.table_z = 0.625` (`sim.py:34`) is the nominal source, but `BulletCamera`
  hardcodes 0.625 and origin (0.15, −0.3) (`camera.py:19`); `perceive` derives heights from
  `info.table_z_m`, so changing the sim table height silently desyncs perception. The workspace
  origin literals are repeated in four files. Perception's colour gate (squared-distance ≤12000)
  depends on the second tuple in `COLORS` matching tiny-renderer output; measured margins today:
  objects 1328–1970 (pass), robot instance 26600, background 28781, table 22994 (reject) — healthy
  2–9× margins, but nothing tests the calibration, so a renderer/material change fails silently as
  "objects not detected". (Importing `COLORS` itself is explicitly *not* a GT leak per skill §3;
  the coupling risk is the hand-synced constants.)
- **Consequence:** single-point changes to table geometry/materials desync perception or scoring
  without any failing test necessarily catching it.
- **Fix direction:** pass table_z/origin from the sim into `BulletCamera` (one source of truth);
  add a calibration assertion/test for rendered colour distances.
- **Issue:** #22 https://github.com/architgore050/robo-arm/issues/22

#### Solution (architect, 2027-01-01) — group G9

Create stdlib-only `roboarm/constants.py` as the single source for table/workspace geometry and the render palette, delete the duplicated definitions across sim/camera/scenarios/verification/harness/smoke, and pin the palette against the perception 12000 gate with a synthetic test. All values and prompt/message bytes are unchanged. [full solution](solutions/22.md). Wave-A foundation PR, lands first; must read solutions/19.md, 21.md, 23.md, 53.md, 70.md — the tolerance constant deliberately stays in verification.py (ORCHESTRATION.md §4).

### M6. Placement oracles disagree: scripted evaluation is xy-only at 5 cm; harness verification is 3 cm with instant-velocity and upright-centre assumptions
- **Severity/confidence:** MINOR · traced.
- **Location:** `roboarm/evaluation.py:98-100`, `roboarm/scenarios.py:88-98`,
  `roboarm/verification.py:19-47`.
- **Evidence:** `evaluate_scenario` success = grasped ∧ released-flag ∧ `evaluate_placement`
  (xy distance ≤5 cm, no on-table/stationary/held-constraint checks). Harness done-claims use
  `verify_placement` defaults (≤3 cm, centre-z within 1.5 cm of the *upright* expected
  `table_z + height/200`, linear ≤0.03 m/s and angular ≤0.5 rad/s at the instant of inspection).
  Consequences: (a) the offline catalog can pass an object that is still falling/bouncing at the
  goal xy; (b) a tipped-but-stable cube (5×5 footprint ⇒ centre z = table+2.5 regardless of
  original height) fails `on_table` for tall cubes even when resting on the table; (c) velocity is
  a single snapshot with no settle/recheck, so pass/fail can depend on inspection timing.
- **Fix direction:** one documented oracle (or an explicit, tested relationship between them);
  settle steps before velocity measurement; derive expected centre-z from the body's actual
  AABB/orientation rather than spawn height.
- **Issue:** #23 https://github.com/architgore050/robo-arm/issues/23

#### Solution (architect, 2027-01-01) — group G10

Replace the two divergent checks with one shared oracle in `verification.py` exposing strict (3 cm) and catalog (5 cm) levels over identical settled/AABB/released/stationary semantics, with the catalog delegating to it from `scenarios.evaluate_placement`. Strict success then implies catalog placement by construction, while episode-level rates remain explicitly non-comparable (migration note required). [full solution](solutions/23.md). After G1a (#16 invariant), G3 (STRICT constant — adopt, do not create; read solutions/70.md), and #45 pins; must read solutions/16.md and 70.md.

### M7. Move acceptance is a single current-seeded IK jump with a 2 cm tolerance — acceptance is path-dependent and some catalog poses are unreachable single-shot
- **Severity/confidence:** MINOR · confirmed (executed probes in three protocols). Known-diagnostic
  (`docs/HARNESS_ASSESSMENT.md:13`), graded MINOR because the reject→replan loop is the designed
  mitigation and rejections are loud, but the path dependence is undocumented API behaviour.
- **Location:** `roboarm/sim.py:35,154-163`; scripted baseline `roboarm/evaluation.py:71-78`.
- **Evidence:**
  - Tolerance 2.0 cm = 40% of a 5 cm cube width; finger opening margin over a 5 cm cube is ~1.5 cm
    per side, so an in-tolerance EE can still strike the cube with a finger (diagnosis records
    ~2 cm nudges during closes).
  - Same target, different history: (54, 8, 15) — direct from home **rejected** (7.6 cm),
    staged via centre (30,30,25) **accepted** (0.1 cm). (9, 10, 4): rejected 2.2 cm staged,
    4.3 cm via overhead protocol. (49, 48, 9) (edge_to_edge green): rejected both protocols
    (12.8 cm staged, 21.2→5.8 cm overhead). (52, 52): 13–29 cm in all protocols.
  - Scripted catalog seed 0 / variation 0: **5/7 succeed**; `tall_and_short` fails the lift-to-goal
    move (3.0 cm) after a successful grasp; `edge_to_edge` fails the descent to its target (4.4 cm).
- **Consequence:** "move to (x,y,z)" has no history-independent meaning; single-shot scripted
  episodes and any retry-free consumer fail at reachable-in-principle poses, and edge_to_edge
  contains a cube ((49,48)) no probed protocol could reach from above.
- **Fix direction:** stage/retry IK inside `execute` (or accept-then-verify with intermediate
  waypoints), document path dependence in the action contract, and give the scripted baseline
  staged approaches for near-corner targets.
- **Issue:** #24 https://github.com/architgore050/robo-arm/issues/24

#### Solution (architect, 2027-01-01) — group G1

Restructure move acceptance into bounded settle-blocks × re-IK rounds (max 4 rounds, same 2 cm threshold and detail strings), so single-shot IK path-dependence no longer masquerades as task failure; the scripted place-descent uses `max(5.0, height_cm)` for tall held cubes. Genuinely unreachable poses still reject loudly at their plateau error, and the prompt/README gain the internal-retry contract sentence. [full solution](solutions/24.md). Same G1b PR as #20+#28 under the combined contract in ORCHESTRATION.md §2; this PR makes the prompt bump v3→v4.

### M8. Diagnostic `fingertips` in run logs are finger joint origins, ~5.8 cm above the true tips (sim-side evidence for harness logging)
- **Severity/confidence:** MINOR · confirmed (executed probe; independently verifies diagnosis L1).
- **Location:** `roboarm/harness.py:138-145` (outside assigned files; explicitly tasked). Sim-side
  geometry: finger joint origins sit 2.66 cm above the EE target plane; tips 3.12 cm below it.
- **Evidence:** probe at z=5 over a 5 cm cube: logged-style joint origins 7.66 cm above table
  (**+2.66 above cube top**), true AABB-low tips 1.88 (**−3.12 below top**); z=6: 8.66 (+3.67)
  vs 2.88. Matches the diagnosis report's +2.67/+3.67 figures to rounding. The diagnosis numbers
  are **confirmed, not refuted**.
- **Consequence:** anyone diagnosing grasp depth from run artifacts sees fingertips apparently above
  the object at *successful* closes — an inverted signal that already misled one investigation and
  required an offline AABB probe to correct.
- **Fix direction:** rename the logged fields to finger-joint origins; log per-finger AABB lowest
  point and tip-to-nearest-object-top clearance.
- **Issue:** #25 https://github.com/architgore050/robo-arm/issues/25

#### Solution (architect, 2027-01-01) — group G6

Gate the diagnostic `tip_clearance_cm` headline (and nearest fields) on each fingertip corner lying within/near the candidate object’s AABB footprint expanded by one finger width, else `null` with an explanatory note; the per-object arithmetic dict stays complete and ungated. Selection is footprint-first with centre distance only as tie-break. [full solution](solutions/80.md). First sequential PR in G6; must read solutions/82.md and 83.md (schema-finality order). GT stays not-model-visible.

#### Solution (architect, 2027-01-01) — group G6

Emit symmetric contacts defaults (`contact_points=[]` plus `contacts_error`) when `getContactPoints` is missing instead of dropping the whole section, and add the seven degradation/cap/raising-logger tests (missing APIs, 32-contact truncation both ways, raising post-action image/capture inside `run_episode`). Success-path payloads stay byte-identical. [full solution](solutions/82.md). Second sequential PR in G6 after #80; must read solutions/80.md and 83.md (merge both contacts-bullet sentences, never duplicate).

#### Solution (architect, 2027-01-01) — group G6

Stamp `diagnostics_schema_version` into the manifest (single per-run stamp beside the existing version fields), document the canonical GT schema including finger_joint_origins-vs-fingertips semantics and 2-vs-3-element AABB vectors in `diagnostics.py`, and carry the rename/cost/length notes downstream into the README run-logs section. [full solution](solutions/83.md). Last PR in G6, after #80/#82 finalise the schema it describes as v1; must read solutions/80.md, 82.md, and 40.md (G5 manifest block).

### M9. Docs-sync: VISION_OCCLUSION_ARCHITECTURE.md (and BENCHMARK_FAILURE_ANALYSIS.md) describe a one-camera, terminal-rejection harness that no longer exists
- **Severity/confidence:** MINOR · traced.
- **Location:** `docs/VISION_OCCLUSION_ARCHITECTURE.md:5,7`; `docs/BENCHMARK_FAILURE_ANALYSIS.md:25`.
- **Evidence:** the vision doc says RoboArm "currently has one fixed virtual eye-to-hand camera"
  and "the harness currently treats one rejected action as terminal". On master 84d835d there is a
  wrist auxiliary camera (`sim.py:71-80,107-139`, documented in `README.md:3`) and rejected
  actions feed a replan loop (`decision_rejected ... asking model to replan`, visible in test
  output). The benchmark-failure doc's "single no-contact close currently terminates the episode"
  is likewise stale. The underlying occlusion analysis and options remain valid.
- **Fix direction:** update both docs; keep the option analysis, mark implemented items.
- **Issue:** #26 https://github.com/architgore050/robo-arm/issues/26

#### Solution (architect, 2027-01-01) — group G14

Banner the vision-occlusion doc as superseded-in-part and surgically rewrite only the stale present-tense claims (two views, wrist implemented, rejection feeding replan within the turn budget) with Implemented/Partial/Open status, keeping the supplied-run history and literature analysis; one line in BENCHMARK_FAILURE_ANALYSIS gets the same treatment. [full solution](solutions/26.md). Docs PR G14 (with #59/#60, shared banner convention); disjoint from #64’s APPROACH-doc line.

### M10. `TableSim(objects=[])` silently substitutes the default scene; `SimObject.x_cm/y_cm` are stale spawn snapshots
- **Severity/confidence:** MINOR · traced.
- **Location:** `roboarm/sim.py:61` (`defaults = objects or [...]`), `roboarm/sim.py:20-26,65`.
- **Evidence:** any falsy objects argument (including an explicit empty list/tuple) yields the
  two default cubes — an empty scene cannot be constructed through the public constructor.
  `SimObject.x_cm/y_cm` are written once at spawn and never updated as bodies move; current
  consumers (`verification.py`, `scenarios.evaluate_placement`) correctly read Bullet state, but
  the fields invite future misuse as live pose.
- **Fix direction:** `objects if objects is not None else defaults`; rename to
  `spawn_x_cm/spawn_y_cm` or update per step.
- **Issue:** #27 https://github.com/architgore050/robo-arm/issues/27

#### Solution (architect, 2027-01-01) — group G19

Make `TableSim(objects=[])` construct an empty scene via an `is not None` check (only None/no-arg gets defaults) and rename the stale spawn snapshots to `spawn_x_cm`/`spawn_y_cm` with no live sync or alias. `height_cm` stays as the static body height. [full solution](solutions/27.md). After #22 (read solutions/22.md for the new sim layout); hunks are disjoint from the G1 grasp/move blocks.

## RESIDUAL

### R1. No orientation verification on move acceptance — low current risk (straight-down only), must-fix before any angle feature
- **Severity/confidence:** RESIDUAL · confirmed by probe (current behaviour) + design doc (future).
- **Location:** `roboarm/sim.py:153,161-163`; `roboarm/types.py:55-62` (no angle fields);
  recommendation in `docs/APPROACH_AND_WRIST_ANGLE_CONTROL.md:55-57,173-181`.
- **Evidence:** acceptance checks EE position only (≤2 cm); the commanded orientation is always
  Euler(π,0,0) and the model cannot request anything else, so today there is no user-facing
  "requested vs achieved orientation" lie. Probe: **every position-accepted straight-down move
  had orientation error 0.00–0.18°** across centre/edge/corner points and three protocols;
  errors >8° occurred only on position-*rejected* moves (e.g. staged (52,52): 13.8° but 20.3 cm
  position error). Precise current risk: **low** — position rejection catches the joint-limit
  cases in these protocols. The PR #5 design doc's ≤10° orientation rejection remains
  unimplemented and becomes load-bearing the moment tilt/roll fields ship (its probes measured
  20–97° silent orientation errors under position-only acceptance for angled requests).
- **Issue:** #28 https://github.com/architgore050/robo-arm/issues/28

#### Solution (architect, 2027-01-01) — group G1

Gate every accepted move on both position (≤2 cm) and orientation (≤10°) measured on the settled pose, with position-first detail precedence so today’s position-failure string is byte-identical and the new orientation detail fires only for the position-passes/orientation-fails class. Accepted-move details gain the measured orientation error for future angle work. [full solution](solutions/28.md). Same G1b PR as #24+#20 — must read solutions/24.md; judged inside the rounds loop per ORCHESTRATION.md §2, not as a standalone post-step check.

### R2. Oracle-grade sensing (perfect segmentation + exact depth) and GT body-id matching in the scripted baseline — disclosed, accepted limitations
- **Severity/confidence:** RESIDUAL · traced.
- **Location:** `roboarm/camera.py:41-52` (segmentation-mask renderer, exact depth conversion),
  `roboarm/perception.py:8-52`, `roboarm/evaluation.py:65-67`, disclosure `README.md:85`.
- **Evidence:** perception consumes renderer instance IDs (error-free segmentation) and exact
  metric depth; README discloses "does not model realistic camera noise, lens distortion,
  exposure". The scripted baseline selects its target estimate by ground-truth `body_id`
  (`evaluation.py:67`) — legitimate evaluator-side scoring, but it means scripted-baseline and
  catalog numbers are oracle-assisted and must not be read as sensor-realistic policy performance.
  No ground truth flows into `perceive()` itself (see Verified sound).
- **Issue:** #29 https://github.com/architgore050/robo-arm/issues/29

## Verified sound

- **No ground-truth leakage into perception (skill §3).** `perception.py` imports only `COLORS`
  (static material constants, explicitly allowed) from `sim.py` and consumes
  `frame.rgb/depth_m/segmentation_ids/camera`. `CameraInfo.table_z_m`/`workspace_origin_m` are
  static calibration constants carried in the frame, not per-object state. Grep of perception.py
  finds no `getBasePositionAndOrientation`, `sim.objects`, or scenario access. GT use in
  `verification.py`/`scenarios.evaluate_placement`/`evaluation.py:67` is scoring-side only.
- **Depth conversion round-trips.** `camera.py:50` z-buffer→metres and `perception.py:18`
  metres→z-buffer are algebraic inverses; unprojection (`perception.py:14-22`) localizes every
  catalog object at initial view within test tolerances (probe: height error 0.00 cm on all 24,
  xy within ~0.7 cm).
- **Colour gate margins are currently healthy** (objects ≤1970 vs robot/background/table ≥22994
  against a 12000 threshold; probe-measured) — the *fragility* is filed as M5, not a live failure.
- **Wrist camera geometry (PR #4 transplant) works as documented:** overhead test in the suite
  passes (fixed view 0 target px, wrist >100 px); probe shows wrist target px growing 375→4570
  through descent; eye/target/up construction (`sim.py:133-137`) is rigid-transform based, so the
  up vector cannot degenerate against the view axis for any achievable pose.
- **Empty grasp is rejected loudly** (`sim.py:173-174`, test-covered); failed moves report measured
  position error in cm (`sim.py:162`); out-of-bounds moves mutate no joints (test-covered).
- **Normal-path grasp contacts are the fingers** (probe while held: contacts on links 9/10 only).
- **Determinism of scenario RNG:** `random.Random(repr((seed, name)))` (`scenarios.py:66`) is
  reproducible across processes; physics steps are fixed-timestep (`sim.py:47-48`). The only
  nondeterministic value in frames is the `time.time()` capture timestamp (`camera.py:52`), which
  does not affect rendered content. (Duplicate per-camera `frame_id` counters — primary and wrist
  both start at 1 — noted but not filed: consumers label views by position, no observed collision.)
- **Catalog scripted baseline behaviour matches docs:** seed 0/variation 0 = 5/7 with
  `tall_and_short` and `edge_to_edge` failing on IK reach, consistent with
  `docs/HARNESS_ASSESSMENT.md:13`.

## Not checked

- GUI rendering path (`gui=True`) and any display-dependent behaviour.
- `roboarm/intent.py` prompt text, `harness.py` episode loop/recovery internals, and
  `run_logging/` beyond the fingertip-diagnostic lines tasked above (other audit areas).
- Benchmark adapters under `benchmarks/` (other audit area); only `evaluation.py` sim-side
  accounting was reviewed.
- Cross-PyBullet-version determinism of physics/IK outcomes (single build probed).
- Coverage against the CI 80% floor (`coverage` unavailable in the venv — result UNKNOWN).
- Real-camera/sensor realism beyond the README disclosure (accepted sim scope per AGENTS.md).
- PR #4/#5 diffs themselves (audit is of master 84d835d state, not of those PRs).
- Whether repeated identical `move` retries eventually converge at (49,48)/(52,52) — only
  single/double attempts were probed; the model recovery loop may find staging sequences, which
  is M7's context, not a refutation of it.

## Issues filed (dedupe: searches for grasp-constraint/fingertip/perception-occlusion/scenario-overlap/
orientation/z_cm/verify_placement/IK-reach/COLORS returned no existing issues; open #13–#15 are
run-logging/intent items in other areas)

- #16 [blocking] double-close orphan constraint — https://github.com/architgore050/robo-arm/issues/16
- #17 [blocking] any-link grasp acceptance — https://github.com/architgore050/robo-arm/issues/17
- #18 [minor] close-approach perception collapse — https://github.com/architgore050/robo-arm/issues/18
- #19 [minor] estimate semantics — https://github.com/architgore050/robo-arm/issues/19
- #20 [minor] z_cm contract / fingertip guard — https://github.com/architgore050/robo-arm/issues/20
- #21 [minor] scenario jitter margins/overlaps/goal — https://github.com/architgore050/robo-arm/issues/21
- #22 [minor] duplicated constants + colour calibration — https://github.com/architgore050/robo-arm/issues/22
- #23 [minor] inconsistent placement oracles — https://github.com/architgore050/robo-arm/issues/23
- #24 [minor] path-dependent IK acceptance — https://github.com/architgore050/robo-arm/issues/24
- #25 [minor] diagnostic fingertips mislabel — https://github.com/architgore050/robo-arm/issues/25
- #26 [minor] stale vision-occlusion docs — https://github.com/architgore050/robo-arm/issues/26
- #27 [minor] empty-objects fallback + stale SimObject xy — https://github.com/architgore050/robo-arm/issues/27
- #28 [residual] orientation verification (pre-angle-feature) — https://github.com/architgore050/robo-arm/issues/28
- #29 [residual] oracle sensing / GT-matched baseline disclosure — https://github.com/architgore050/robo-arm/issues/29
