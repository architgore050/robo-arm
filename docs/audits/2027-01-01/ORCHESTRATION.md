# Fix orchestration — 2027-01-01 audit solutions (53 issues)

Clash-resolver ruling for the solution files in
[`solutions/`](solutions/). Base: `master@38b0e16` + `docs/TODO.md`
(PR #103). Every solution file carries an "Orchestration amendment"
section naming its group; where an amendment conflicts with earlier
text in that file, the amendment (and this document) governs.

**Totals: 53 accepted issues → 25 fix groups → 34 PRs** (one fix
subagent per group; sequential PRs inside a group are always by the
same writer, in the order stated). Default is one PR per group;
multi-PR groups are justified per-row below (separable critical
fixes, architect-mandated separation, or schema-finality ordering).

## Group table

| Group | Issues | Fix-subagent scope (one line) | Principal files | Landing order / dependencies | PR shape |
|---|---|---|---|---|---|
| G1 | #16, #17, #20, #24, #28 | `sim.execute` grasp lifecycle + bounded move rounds with tip/orientation gates | `roboarm/sim.py`, `roboarm/evaluation.py`, `roboarm/intent.py` (prompt v4), `README.md` | After G9 (#22 layout). G1a first (critical), then G1b. Combined contract §2. | **2 sequential PRs, same writer:** G1a #16+#17 (same grasp block — one PR per both architects); G1b #24+#20+#28 (one rounds-loop rewrite). Justification: critical grasp fix must land/review independently of the move restructure. |
| G2 | #19, #78 | Visible-top height/width semantics, summary diagnostics, grasp prompt (authoritative `grasp_z_cm`, descend/close never batched) | `roboarm/perception.py`, `types.py`, `intent.py`, `evaluation.py` | After G1b (prompt v4 + place-z) and G23 (#87 pins). Bumps prompt v4→v5 once. | **1 PR** (combined; one paragraph, one writer, one bump — §3). |
| G3 | #38, #70, #72, #36, #42 | Done-claim feedback gating, single 3 cm tolerance constant, callback guard, invalid-turn timing | `roboarm/verification.py`, `harness.py`, `intent.py`, `tests/test_cli_live.py` | Internal order #70→#42→#36→#38→#72. Creates `STRICT_PLACEMENT_TOLERANCE_CM` (§4). After G7a (#49 harness region) or rebase on it. | **1 PR** (one `run_episode` loop, final strings §5). |
| G4 | #32, #33 | Free-text credential patterns, then usage-detail recursion | `roboarm/run_logging/sanitize.py` | #32 before #33; #32 before G8 (#58). | **2 sequential PRs, same writer.** #33's architect: "Do not combine into one PR" (widening vs narrowing redaction need separate probes/attribution); same writer reuses #32's token-count helper. |
| G5 | #15, #40, #96 | Chat choice-field promotion + honest-null synthesis + fsync; policy `source`; console tee + per-capture timings | `run_logging/{chat_history,session}.py`, `settings.py`, `harness.py` | After G18 (#64 session fallback). Before G6 (#83), G24 (#94). | **1 PR** (`finish()`/manifest union resolved once). |
| G6 | #80, #82, #83 | Footprint-gated `tip_clearance_cm`; degradation/cap tests + contacts defaults; `diagnostics_schema_version` stamp + downstream docs | `harness.py`, `run_logging/{diagnostics,session}.py`, `README.md`, tests | #80→#82→#83 strictly; after G5. | **3 sequential PRs, same writer.** Justification: each landing's docs/schema must be true at land time; the v1 stamp (#83) is defined over post-#80/#82 final schema. |
| G7 | #49, #51, #52, #50, #55, #57 | Structured termination kinds; guarded discovery + enrollment cap/estimate + RGB whitelist; paired-task memoisation + interrupt-safe summaries | `benchmarks/live_evaluation.py`, `model_catalog.py`, `adapters.py`, `converted/libero_agentic.py`, `roboarm/{intent,harness}.py` (#49 plumbing) | #49 (critical) first; G7b main() sequence §6; G7c loop (§6). | **3 sequential PRs, same writer:** #49 alone (critical, separable); #51+#52+#50 one PR (architects designed one combined `main()` sequence); #55+#57 one PR (#57: "one loop rewrite in a single PR"). |
| G8 | #34, #58 | Benchmark reasoning labelling, then sanitize wiring of every live-artifact write | `benchmarks/live_evaluation.py`, `tests/test_live_evaluation.py` | After G4a (#32 patterns) and G18 (`_safe_component`). #34 before #58. | **2 sequential PRs, same writer** (both architects chose #34→#58; #58 keeps #34's enrichment verbatim). |
| G9 | #22 | Single-source table/workspace constants + colour calibration test | `roboarm/constants.py` (new), `sim/camera/perception/scenarios/verification/intent/harness.py`, `benchmarks/smoke.py` | **Wave A, first.** Before G1/G2/G3/G10/G19. | 1 PR (individual). |
| G10 | #21, #23 | Clamp/resample scenario jitter; shared strict/catalog placement oracle | `roboarm/scenarios.py`, `verification.py`, `evaluation.py`, `docs/MODEL_EVALUATION.md` (#23 note) | #21 after G9; #23 after G9+G1a+G3+G21(#45). | **2 sequential PRs, same writer** (disjoint `scenarios.py` functions; separable risk: spawn validity vs oracle semantics). |
| G11 | #39, #44 | Coverage generation on failure path; smoke under coverage + floor 85 | `.github/workflows/ci.yml` | After G18 (SHA pins). #39 then #44. | **2 sequential PRs, same writer** (both architects: separate PRs; §7 combined shape). |
| G12 | #61, #88 | README batch/live-command/wheel/loop-attribution + fused-view clause | `README.md` | After G1b/G10a/G6 README edits land. | **1 PR** (#88's architect: combined README PR preferable; disjoint hunks). |
| G13 | #54, #63 | MODEL_EVALUATION artifact layout + dated superseded-policy heading | `docs/MODEL_EVALUATION.md` | After G10b (#23 migration note, disjoint section). | **1 PR, 2 commits** (#63's architect's preferred shape; keep commits separate). |
| G14 | #26, #59, #60 | Dated superseded banners/corrections for the three stale assessment docs | `docs/VISION_OCCLUSION_ARCHITECTURE.md`, `BENCHMARK_FAILURE_ANALYSIS.md`, `HARNESS_ASSESSMENT.md`, `BENCHMARK_REVIEW.md` | Any time after G10b; banner convention shared. | **1 PR, 3 commits** (one per file; grouped only for the shared banner convention — explicitly NOT merged semantically, see §9). |
| G15 | #48 | AGENTS.md Testing Guidelines list every CI gate | `AGENTS.md` | After G11 (mirror final ci.yml: smoke under coverage, floor 85). | 1 PR (individual group). |
| G16 | #41, #102, #99 | Anchor `/build/`+`/dist/`, `*.swp.backup` ignores, editorconfig md trim | `.gitignore`, `.editorconfig`, one stray space in APPROACH doc | Any time; before G15. | **1 PR** (three 1–2-line config hunks, one theme). |
| G17 | #53 | Benchmarks import canonical scenario/prompt/catalog/tolerance sources | `benchmarks/{live_evaluation,model_catalog}.py`, `converted/*_agentic.py`, `roboarm/settings.py` | After G2, G3, G7, G25. Last benchmarks PR. | 1 PR (individual group; depends on all its sources existing). |
| G18 | #64 | Grouped hygiene residuals (its own 7 items: doc line-ref, PR template, session fallback, path hardening, SHA pins, `.env.example`, superseded pointer) | `session.py`, `live_evaluation.py`, `ci.yml`, docs/config | Before G11, G5, G8. | 1 PR (individual group — the issue is already a grouped residual; splitting it across groups would break its one-PR design). |
| G19 | #27 | `objects=[]` honoured; `spawn_x_cm`/`spawn_y_cm` rename | `roboarm/sim.py`, tests | After G9; disjoint from G1 hunks. | 1 PR (individual). |
| G20 | #37 | Shield `RunArtifactsTests` from ambient `ROBOARM_MODEL_*` | `tests/test_run_artifacts.py` | Wave A (before G5/G6 test edits). | 1 PR (individual, tests-only). |
| G21 | #45 | Pin concrete outcomes in evaluation tests | `tests/test_evaluation_suite.py`, `test_benchmark_evaluation.py` | Before G10b (#23). | 1 PR (individual, tests-only). |
| G22 | #47 | `disable_run_artifacts=True` in two cli tests | `tests/test_cli_live.py` | After G3 (disjoint methods; one rebase). | 1 PR (individual, tests-only). |
| G23 | #87 | Pin each healthy-primary fusion term | `tests/test_perception.py` | Before G2 (#19). | 1 PR (individual, tests-only). |
| G24 | #94 | Combined 600 s worst-case cap in settings | `roboarm/settings.py`, `.env.example` | After G5 (#40). | 1 PR (individual). |
| G25 | #56 | SIMPLER `episode_runner` injection + end-to-end test | `benchmarks/converted/simpler_agentic.py`, test | Any time before G17; disjoint from G7's LIBERO work. | 1 PR (individual). |

## 2. Combined `sim.execute()` contract (G1 — binding on both PRs)

G1a (grasp branch) and G1b (move branch) implement one contract.
Writers must not implement their issue standalone and "rebase later".

**Grasp branch (#16 reject + #17 selection, in this order):**
1. Reject-before-mutation guard at branch top: if already holding
   (`held`/`_grasp_constraint` set), reject the close; create/replace
   nothing, clear nothing.
2. Candidate selection (#17): finger-link (9 and 10) contacts only;
   require both fingers on a single object; deterministic selection;
   ambiguous/multi-object or link-8-only contacts reject with no
   constraint created and `held` unchanged (the old
   `held = next(..., None)` clearing line is deleted).
3. Success: create the single grasp constraint bound to the selected
   object (defensively remove any pre-existing tracked constraint
   first — unreachable after step 1, kept as belt-and-braces).
   `open` removes the tracked constraint and clears `held`
   (`_release_grasp()` helper).

**Move branch (#24 rounds + #20 guard + #28 orientation, per IK round):**
1. Compute the IK candidate from current joints (unchanged call).
2. **#20 tip guard on this round's candidate** (temp-reset AABB
   probe, joint state restored, no stepping): predicted fingertips
   below table top + 0.2 cm ⇒ terminal reject, no motor command that
   round. (Per-round, not final-candidate-only: an intermediate
   round must never step tips through the table; under the fixed
   straight-down orientation the destination is round-invariant, so
   terminal-on-first-failure loses no reachable move.)
3. Motors, then up to 3 settle blocks × 180 steps with #24's
   stall-breaks. After each block: position error; orientation error
   judged only when position passes.
   - Both gates pass (≤2.0 cm, ≤10°) ⇒ accept; success detail gains
     #28's orientation suffix.
   - Position passes, orientation fails ⇒ break to the next re-IK
     round (settling continues); terminal orientation rejection only
     after the final round, position-first detail precedence
     (#28 §3 strings verbatim).
4. After max rounds (4): terminal rejection reports the plateau
   position error in today's exact format (or the orientation detail
   if position passes but orientation never does).

`evaluation.py` companions land in the same PRs: G1b place-descent
`max(5.0, estimate.height_cm)` (#24); G2 later aligns the descend to
`grasp_z_for_height(...)` (#19) — the place-z formula is unchanged in
meaning under top-height semantics (healthy estimates are numerically
identical) and G2's writer must re-verify it, not rewrite it blindly.

## 3. Prompt-version chain (G1b → G2) — OVERRIDES #19/#24/#78 drafts

Three solutions touch the same prompt paragraph and each drafted its
own bump (all from v3). Ruling — one bump per landing PR, in order:

1. **G1b (#24): v3 → v4.** Adds only the bounded-internal-retries
   sentence (after the rejected-action sentences) + README wording.
2. **G2 (#19+#78 combined): v4 → v5, once.** Final grasp paragraph =
   #19's clause (`height_cm` = estimated top; `median_surface_cm`/
   `source_frame` diagnostics; `width_cm` = largest visible extent)
   followed by #78's §4 text (`grasp_z_cm` authoritative/derived-only
   gloss; descend to `grasp_z_cm` and close **never in the same
   response** — separate checked steps defined). #24's retry sentence
   is preserved verbatim. #19's pinned substrings that #78
   deliberately deletes (`descend to about this z_cm`) are updated in
   G2's tests; `descend and close as separate checked steps`,
   `height_cm/2+3.1`, sliver-retention clauses survive.

Rationale for combining #19+#78 (override of both architects'
sequential v4/v5 drafts): same paragraph, same writer available,
avoids an intermediate prompt that is still ambiguous and a wasted
version; traceability is per-commit inside G2. #24's bump is *not*
combined into G2 because its sentence describes G1b's own behaviour
change and must land with it.

`#53` (G17) lands after G2 and replaces the benchmarks prompt-version
literal with a `PROMPT_VERSION` import, ending the manual sync chain.

## 4. Tolerance-constant ruling (G3 creates; #23/#53 adopt)

- **One creation point:** `STRICT_PLACEMENT_TOLERANCE_CM = 3.0` in
  `roboarm/verification.py`, created by **G3 (#70)** — its architect
  designated #70 creator; the first commit of G3's single PR.
- **#23 (G10b) adopts**: keeps the name/value/default, adds
  `CATALOG_PLACEMENT_TOLERANCE_CM = 5.0` + settle constant, and makes
  `tolerance_cm=None` resolve to the strict default. #23's draft
  claim to create the constant is overridden (see its amendment).
- **#53 (G17) adopts**: all references renamed (resolver-applied) to
  `STRICT_PLACEMENT_TOLERANCE_CM`; its conditional creation clause is
  void — G17 lands after G3 by construction.
- **Not** `constants.py` (#22 owns geometry only there) and **no
  alias** under any name — two canonical names recreate the drift
  surface. Catalog 5 cm is a different quantity and stays distinct.

## 5. Ratified harness done-claim feedback formats (G3)

Final strings (from `solutions/38.md` §5, ratified verbatim; `T` =
`STRICT_PLACEMENT_TOLERANCE_CM`, formatted `:g`, rendering `3` today):

| Branch | Final feedback |
|---|---|
| Missing fields (unchanged) | `completion claim did not include an object id and target; expected goal ({gx:g}, {gy:g}) cm within {T:g} cm` |
| Wrong object, target visible | `completion claim named {claimed}; task target is body-{N}; expected goal ({gx:g}, {gy:g}) cm within {T:g} cm` |
| Wrong object, target occluded (#38 new) | `completion claim named {claimed}; target is not currently visible — re-observe/re-identify from camera views; expected goal ({gx:g}, {gy:g}) cm within {T:g} cm` |
| Outside tolerance | `completion claim named a goal outside the task's {T:g} cm tolerance; expected goal ({gx:g}, {gy:g}) cm within {T:g} cm` |
| Failed verification | `completion claim rejected: {verification.detail}; expected goal ({gx:g}, {gy:g}) cm within {T:g} cm` |

One shared `expected_goal` variable; no site re-spells goal/tolerance.
#38's visibility gate is the only branch-2 change; #70 touches only
the constant-parameterisation; #72's custom-goal test lands last in
the same PR; #36's timing accumulation happens in the
`except RuntimeError` branch after #42's callback guard.

## 6. Benchmarks `main()` + loop combined sequences (G7/G17)

**`main()` startup (G7b, one PR — #51+#52+#50):**
1. Parse args; validate `--max-models`/`--yes` (#52) before any network.
2. Guarded catalog discovery (#51): failure ⇒ warning +
   `free_models=()` only if `--model`/`--include-muse`, else
   infrastructure-unavailable `parser.error` — before any estimate prints.
3. `supports_image` filter; unfiltered `by_id` map (#50); per-id
   verdicts: default-model shortcut → #51 unverifiable-on-outage →
   #50 `supports_image`/label checks → not-a-current-free error.
4. Empty-candidates `parser.error` (unchanged position).
5. Labels via #50's exact whitelist (`IMAGE_INPUT_MODALITY`).
6. #52 estimate + cap gate over final enrolled candidates only.
7. `run_live_matrix`.

**Matrix loop (G7c, one PR — #55+#57):** memoised
`tasks[(scenario, seed)]` built once before the model loop (#55),
inside #57's outer try/finally; periodic + terminal summaries read
`results` only (never re-invoke the factory); aborted in-flight
episode finished as aborted and classified by #49's taxonomy.

**G17 (#53) after G7**: scenario lists → `scenario_names()`,
prompt-version literal → import (post-G2 final version), `CATALOG_URL`
→ `settings.py`, adapter tolerances → `STRICT_PLACEMENT_TOLERANCE_CM`.

## 7. Combined `ci.yml` contract (G18 → G11 → G15)

- G18 (#64) first: the three `uses:` lines pinned to full SHAs (only
  those lines).
- G11 PR1 (#39): split into generate (`if: always()`, no-data
  tolerant) → upload (`always()`, unchanged) → threshold
  (success-only). Floor value untouched (80).
- G11 PR2 (#44): smoke step becomes `coverage run --append …`;
  policy comment updated; **threshold step** (not the generation
  step) goes to `--fail-under=85`. (#44 §3's single-step shape is
  overridden — see its amendment.)
- G15 (#48) last: AGENTS.md mirrors the landed ci.yml exactly.

## 8. Landing order

Waves are dependency summaries, not a claim that everything in a wave
must serialize; parallelism is safe exactly where no dependency is
listed above.

- **Wave A (foundations):** G9 (#22), G18 (#64), G20 (#37), G21 (#45),
  G23 (#87), G16 (#41/#102/#99), G19 (#27, after G9), G4a (#32), G1a (#16+#17).
- **Wave B (core behaviour):** G1b (#24+#20+#28, prompt v4), G7a (#49),
  G3 (#70→#42→#36→#38→#72; creates STRICT), G4b (#33), G10a (#21), G8a (#34).
- **Wave C (dependents):** G2 (#19+#78, prompt v5), G5 (#15+#40+#96),
  G7b (#51+#52+#50), G8b (#58), G10b (#23), G6 (#80→#82→#83, after G5).
- **Wave D (loop + docs):** G7c (#55+#57), G25 (#56), G22 (#47), G24 (#94, after G5), G12 (#61+#88), G13 (#54+#63), G14 (#26/#59/#60).
- **Wave E (final sync):** G11 (#39→#44; may start earlier once G18 lands), G15 (#48, after G11), G17 (#53, last).

**Critical path:**
G9 (#22) → G1a (#16/#17) → G1b (#24 prompt v4) → G2 (#19+#78 v5) → G17 (#53 import);
in parallel G4a (#32) → G4b (#33) and G4a → G8 (#34→#58);
G9/G1a/G3(STRICT) → G10b (#23) → G13; G18 → G11 → G15.

## 9. Explicitly NOT merged (and why)

- **#33 not in #32's PR** (same writer, sequential): widening
  free-text redaction vs narrowing structured redaction — separate
  probes/attribution (architect ruling, kept).
- **#16/#17 not in G1b's PR** (same writer, sequential): the critical
  grasp-safety fix must be reviewable/landable without the move
  restructure.
- **#49 not in G7b/G7c**: critical classifier; separable and first.
- **#22 not merged with #70/#23/#53**: geometry constants (sim-side)
  vs oracle tolerance (verification-side) are different ownership;
  merging would blur the one-home-per-concept ruling (§4).
- **#21/#23 sequential, not one PR**: disjoint functions, disjoint risk.
- **#26/#59/#60 grouped only as commits in one docs PR**: banners
  share a convention, but no content depends across files; each
  commit must stand alone if the PR is split in review.
- **G12/G13/G14 not merged into one mega-docs PR**: different files,
  different landing dependencies (README after code groups;
  MODEL_EVALUATION after #23; AGENTS after G11). Per-file grouping
  minimises conflicts with in-flight code PRs touching the same docs.
- **#37/#45/#47/#87 not bundled into a tests mega-PR**: each pins a
  different module's behaviour and lands at a different point in the
  dependency graph (before #23, before G2, Wave A shield…). Bundling
  would force the earliest deadline on all of them.
- **#64 not split**: it is itself the grouped-residuals issue; its
  seven items land in its one PR, sequenced before its neighbours.

## 10. Warnings register (must-read sibling solutions)

Every solution's amendment repeats its row; this is the index.
"Read before implementing" = open that `solutions/NN.md` first.

| Writer of | Must read | Why |
|---|---|---|
| G1 (#16/#17) | each other | Same 20-line grasp block; combined contract §2. |
| G1b (#20/#24/#28) | each other | One rounds loop; §2 is binding, standalone drafts overridden. |
| G2 (#19) | #78, #24, #87, #20 | Same prompt paragraph/version chain (§3); fusion pins first. |
| G2 (#78) | #19 | Combined PR; final paragraph composition (§3). |
| G3 | #38+#70+#72+#36+#42 among themselves | Shared `expected_goal`, one constant, §5 strings. |
| G4 (#33) | #32 | Reuse extracted helper; constants block shared. |
| G5 | #64, #42, #83, #94 | Session fallback lands first; `callback_error` never promoted to chat; stamp/timings wording owned by G6#83 after. |
| G6 (#82/#83) | #80, each other | Schema-finality ordering; merge contacts-bullet sentences, never duplicate. |
| G7a (#49) | #51/#52/#50/#55/#57, #42 | Same file/writer sequence; trace-shape interplay with callback guard. |
| G7b | #51+#52+#50 among themselves; #53 | One combined `main()` sequence (§6); CATALOG_URL move is G17's, not now. |
| G7c (#55/#57) | each other, #49 | One loop rewrite; aborted episodes classified by #49. |
| G8 (#58) | #34, #32, #64 | Keep #34 enrichment verbatim; patterns prerequisite; `_safe_component` disjoint. |
| G9 (#22) | #19, #21, #23, #27, #53, #70 | Lands first; creates geometry constants only (§4). |
| G10 (#21) | #22, #23 | Derive bounds from constants.py; disjoint scenarios.py function. |
| G10 (#23) | #70 (G3), #16 (G1a), #45, #22, #21 | Adopt STRICT (§4); released-soundness conditional on #16 invariant; re-probe #45 pins. |
| G11 | #64, each other | SHA pins first; #39 structure + #44 value (§7). |
| G12/G13/G14 docs | #20/#24/#21/#83 (README), #23 (MODEL_EVALUATION), #63/#59 cross-refs | Earlier docs edits land first; cite runs by date+policy. |
| G15 (#48) | #39/#44 final ci.yml | Mirror landed gates (floor 85, smoke under coverage). |
| G17 (#53) | #70, #23, #51, #56, #19/#78 | Adopt STRICT; post-G2 version import; same-file disjoint lines with #51/#56. |
| G18 (#64) | #39/#44, #40, #58, #41/#102 | Its ci/session/live regions precede those groups. |
| G19 (#27) | #22, #16/#17 | Post-#22 sim layout; disjoint grasp hunks. |
| G20 (#37) | — (Wave A) | Later test_run_artifacts writers (G5/G6) must preserve the shield. |
| G21 (#45) | #23 | Pins first; #23 re-baselines explicitly if outcomes flip. |
| G22 (#47) | #38/#72 (G3) | Same test file, disjoint methods. |
| G23 (#87) | #19 | Land first; G2 keeps pins green unmodified. |
| G24 (#94) | #40 (G5), #53 | Settings composition after source snapshot; disjoint regions. |
| G25 (#56) | #57, #53 | LIBERO/SIMPLER disjoint; tolerance import later in same file. |

### Overrides applied to architect drafts (summary)

1. Prompt chain: #19/#24/#78's three independent v3→v4 bumps →
   G1b v4, then combined G2 v5 (§3).
2. #23 creating `STRICT_PLACEMENT_TOLERANCE_CM` → G3/#70 creates it;
   #23/#53 adopt (§4). #53's `PLACEMENT_TOLERANCE_CM` renamed
   throughout by the resolver.
3. #22's "tolerance could live in constants.py" → stays in
   `verification.py` (§4).
4. #20/#28 standalone-or-rebase framings → mandated integration into
   #24's rounds loop in one G1b PR (§2).
5. #44's combined always()+fail-under step → #39's three-step
   structure with #44's value in the threshold step (§7).
6. #48's drafted `--fail-under=80`/smoke-outside-coverage text →
   mirror final ci.yml (85, `--append`) after G11.
7. #78's separate post-#19 PR → combined into G2 (§3).
