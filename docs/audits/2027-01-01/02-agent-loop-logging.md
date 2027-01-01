# Audit 02 — Agent loop & logging (harness, intent/model client, settings, CLI, run_logging, chat history)

- **Area:** `roboarm/harness.py`, `roboarm/intent.py`, `roboarm/settings.py`, `roboarm/cli.py`, `roboarm/run_logging/**` (`model_catalog.py` does not exist in this tree)
- **Base:** master `84d835d` ("Add per-run artifact logging for model episodes (#7)"), branch `agent/repo-audit-2027-01-01`
- **Date:** 2027-01-01 · Code-review skill followed (independent reviewer, no code edits, evidence = executed probes + file:line traces)
- **Live evidence integrated:** `artifacts/diagnosis-2027-01-01/REPORT.md` in the main checkout (3 live `muse-ember-1.1` runs, cited below as "diagnosis H#/L#")
- **Verdict:** 1 BLOCKING, 10 MINOR, residuals listed — **not clean**; the blocking item makes non-canonical tasks unscorable.

## Verification (exact commands, interpreter `/home/archit-gore/projects/robo-arm/.venv/bin/python`, cwd `/tmp/opencode/robo-arm-audit`)

- Full suite: `python -m unittest discover -s tests` → **Ran 113 tests in 5.150s, OK**
- Assigned subset: `python -m unittest tests.test_intent_harness tests.test_run_artifacts tests.test_cli_live tests.test_cli_args` → **Ran 61 tests, OK**
- Probe script 1 (`/tmp/opencode/audit02_probe.py`, sections A–F): planted secrets, attempt records, chat byte-equality + reasoning, harness GT/goal/terminal behaviour, manifest snapshot, run_logging imports — output quoted per finding.
- Probe script 2 (`/tmp/opencode/audit02_probe2.py`, sections G–H): `on_request` exception propagation; `inference_s` accounting.
- No live/paid model calls made. No code edited. No git commits.

---

## BLOCKING

### F1 [blocking][implementation][confirmed] Hidden internal goal: done-claims verified against undisclosed scene goal (54,8) ±3 cm; rejection feedback never states the expected goal

- `roboarm/harness.py:524-533`: a `done` claim whose `goal_xy_cm` is >3 cm from `scene.goal_xy_cm` is rejected with reason `"completion claim named a goal outside the task's 3 cm tolerance"` — the expected goal `(54, 8)` is never disclosed. Same withholding at `:545` (`verification.detail` = `"placement failed: at target"`, `roboarm/verification.py:44-46` names failed flags only).
- The task string is never parsed for a goal anywhere in `harness.run_episode`; scoring always uses `scene.goal_xy_cm` (`:534`), which reaches only the logger manifest (`run_logging/session.py:536` `goal_xy_cm`, `:318-319` in harness `create_run_logger` call) — logger-visible, model-invisible. The prompt's done instruction (`roboarm/intent.py:161-163`) likewise never mentions any goal coordinate.
- Probe D2 (centre claim `(30,30)` then correct claim): turn-2 history fed to the model was verbatim `rejected=completion claim named a goal outside the task's 3 cm tolerance` — probe C7/D2 confirmed no `54` anywhere in the wire payload when the task text does not state coordinates. Director's-cut: the model can only succeed if the free-text task happens to state (54,8).
- Contradicts `README.md:80`: "The claimed goal is still supplied by the model, so this verifies physical placement at that claimed coordinate; it does not independently parse arbitrary task language" — code verifies at the *scene* coordinate, not the claimed one.
- Live corroboration: diagnosis H7 (REPORT.md:178-184) — Run 1 placed the cube at GT (29.4,31.0) for a "center of your workspace" task and both done-claims were rejected; "centre tasks can never succeed"; L10 (:274-277): manifest `goal_xy_cm` is logger-visible only.
- **Consequence:** any task phrased without the literal internal coordinates (centre tasks, paraphrases, other destinations) is unscorable, and the feedback loop cannot converge because it withholds the target. This also silently invalidates capability comparisons across task phrasings.
- **Fix direction (human triage):** either (a) fail fast at episode start when the task text and `scene.goal_xy_cm` disagree, or (b) disclose the expected goal in done-rejection feedback (the goal is task specification, not hidden simulator GT), or (c) verify against the model-claimed goal per README:80 and drop the hidden-goal gate. Whichever is chosen, align `README.md:80` in the same change. Add a regression test: centre-phrased task + centre done-claim must not be rejected for an undisclosed coordinate.

---

#### Solution (architect, 2027-01-01) — group G3

Create `STRICT_PLACEMENT_TOLERANCE_CM = 3.0` in `verification.py` (the oracle module owning the default) and adopt it at the harness gate, the explicit `verify_placement` call, and both feedback texts formatted `:g` — byte-identical strings at today’s value, with the sharing pinned behaviourally by a custom-tolerance test. README prose stays literal by documented decision. [full solution](solutions/70.md). First commit of the G3 PR and the single creation point for #23/#53 (ORCHESTRATION.md §4); must read solutions/38.md for the final formats.

#### Solution (architect, 2027-01-01) — group G3

Add one test that patches `harness.make_scenario` to a custom goal (10, 20) and asserts done-rejection feedback discloses “(10, 20)” and not “(54, 8)”, closing the mutation-surviving hardcode gap. Existing default-scene literal pins stay as the native-rendering pins beside it. [full solution](solutions/72.md). Same G3 PR, lands last internally; must read solutions/38.md and 70.md (shared `expected_goal`).

## MINOR

### F2 [minor][implementation][confirmed] Prompt gives no grasp-depth rule linking `z_cm` to `height_cm` / fingertip reach

- `roboarm/intent.py:148-164` (full prompt, probe C4/C5 executed): the only z guidance is bounds `z_cm [0,30]` (`:141` action_limits) and "use metric estimates". The word "height" does not appear in the prompt; nothing relates commanded `z_cm` to the summary's `height_cm` (`:121-123`, probe C6 shows `height_cm: 5.0` present in the sensor summary), to the EE offset, or to tip reach. The working scripted rule `z = height_cm` exists only in the offline baseline (`evaluation.py`, invisible to the model).
- Diagnosis H2 ruled this IN as enabling cause (REPORT.md:146-152): successful closes at `z=5`/`z=6` (R1/R3) vs R2 never below `z=10`; geometry threshold derived at REPORT.md:75-91 (tips enter a 5 cm cube's span only when `z_cm ≲ 8.1`; at `z=10` tips sit ≈1.9 cm above the top).
- **Consequence:** descent/close depth is improvised per run (diagnosis H8 stochastic variance); premature closes above the object are one sampled decision away at all times.
- **Fix direction:** add one prompt sentence anchoring grasp z to the perceived `height_cm` (e.g. descend so commanded `z_cm` is at/below `height_cm` before closing, and keep using the last known `height_cm` if the object drops out of the summary at close approach), with geometry numbers validated against the hand model. Regression-test the prompt text pins the rule.

#### Solution (architect, 2027-01-01) — group G2

Make the prompt state explicitly that descend-to-`grasp_z_cm` and close are separate checked steps in separate responses — never batched — with `grasp_z_cm` named authoritative and the `height/2+3.1` gloss demoted to derivation-only. This preserves the PR #69 intent and the post-descend wrist-centring check instead of flipping policy on a legibility fix. [full solution](solutions/78.md). Combined into the G2 PR with #19 (single v4→v5 bump after G1b); must read solutions/19.md.

### F3 [minor][security][confirmed] Sanitizer misses free-text `key=value` / `key: value` / JSON-in-string / `sig=` secret forms

- `roboarm/run_logging/sanitize.py:43` `_TOKEN_VALUE_RE` requires whitespace between `token` and the value, so `token=...`, `api_key: ...`, `password=...` escape both the bare-token rule (`:86-90`) and the URL-param rule (`:77-83`, needs a leading `?`/`&` and a secret-keyed param name — `sig` is not in `_KEY_SUBSTRINGS` `:26-30`). JSON embedded inside a string value is never parsed, so `{"api_key": "..."}` as a *string* passes through (`redact_text` `:93-99` only).
- Probe A executed (expected credential values planted, none equal to env):
  - A2 `token=Plant3dBareToken99` in an exception string → **leaked verbatim**
  - A3 `api_key: Plant3dColonKey77xyz` → **leaked**
  - A4 JSON-in-string `{"api_key": "Plant3dJsonKey88"}` → **leaked**
  - A6 `?sig=Plant3dSig99Value` → **leaked**
  - A9 `password=Plant3dPass99!` → **leaked**
  - Controls that work: A1 env-exact value redacted in any form (exact-value scrub `:47-55,94-95` — this covers the real `OPENAI_API_KEY`/`OPENCODE_SESSION_ID`); A7 `Bearer …` redacted; A8 bare `sk-…` redacted.
- `README.md:67` claims credential URL query parameters and bearer tokens "are redacted before anything is written" — overbroad for the forms above.
- **Consequence:** secrets that reach artifacts via provider error bodies (see #14 — bodies are not yet captured, but any future capture flows through this sanitizer), signed-URL `sig` params, or model/provider free text in exceptions/`raw_response` strings are persisted verbatim in shared run artifacts. The configured API key itself is covered by exact-value scrubbing, which is why this is MINOR not BLOCKING.
- **Fix direction:** extend `redact_text` with a `key\s*[:=]\s*"?value` pattern for credential-shaped key names (incl. `sig`/`signature`), which also catches JSON-in-string; preserve the narrative carve-outs (`token count is 3` stays, A5-style short alphabetic values stay ambiguous by design). Add probe-style regression cases to `test_run_artifacts.py` alongside the existing `:197` test.

#### Solution (architect, 2027-01-01) — group G4

Extend `redact_text` with one credential vocabulary for free text: `key[:=]value` assignments (including JSON-in-string and `sig` without substring false positives), `Authorization` Basic/raw forms, and URL userinfo/`sig` parameters, applied idempotently after the existing env-exact pass. Dict-key and Bearer handling already work and are untouched. [full solution](solutions/32.md). Lands first in G4 (same writer’s #33 PR follows, reusing the token-count helper — read solutions/33.md), and before #58 consumes these patterns.

### F4 [minor][implementation][confirmed] Token-usage detail dicts wholesale redacted — cost accounting destroyed in artifacts

- `roboarm/run_logging/sanitize.py:71-74`: `_is_token_count_key` exempts a key only when its value is numeric. Dict-valued usage details (`completion_tokens_details`, `prompt_tokens_details`, `opencode.tokens`) hit the `token` substring rule (`:26-30`, applied `:109`) and become `"[REDACTED]"`.
- Probe A10/C12 executed: `{"total_tokens": 42, "completion_tokens_details": {"reasoning_tokens": 5}, "opencode": {"tokens": {...}, "allowance": 0.5}}` → details and `opencode.tokens` redacted, `allowance` and top-level counts survive. Diagnosis L7 confirms live (`'[REDACTED]'` sub-fields; allowance spend on timed-out attempts invisible).
- **Consequence:** per-run artifacts cannot answer cost questions the logging was built for; readers cannot tell logger redaction from provider behaviour (provenance unstated).
- **Fix direction:** exempt known usage-detail key families (`*_tokens_details`, `tokens` subtrees whose leaves are all numeric counts) by recursing instead of replacing; keep redacting any string leaf. Note provenance in summary rendering.

#### Solution (architect, 2027-01-01) — group G4

Recurse the known `*_tokens_details`/`opencode.tokens` subtrees in counts-only mode — numeric leaves preserved, everything else redacted — instead of wholesale-redacting the dict and losing cached/reasoning/cache breakdowns. Cost aggregation is verified unchanged. [full solution](solutions/33.md). Second sequential PR in G4 after #32 (separate PR by design); must read solutions/32.md and reuse its extracted helper.

### F5 [minor][implementation][confirmed] Opaque `reasoning_details` blobs stored verbatim twice (events + chat), unreadable for diagnosis

- `roboarm/intent.py:330-334` detects reasoning across `reasoning_content`/`reasoning`/`thinking`/`reasoning_details`; `roboarm/run_logging/chat_history.py:125` stores the full `response_message` verbatim, and `session.py:269-277` copies the whole trace (including `response_message`) into the `model_request` event. Live diagnosis L2: provider returned `reasoning_details[0].data` opaque blobs (5.5k–175k chars, no text field) on 31/31 successful calls; events files 449–527 KB for 8–12 turns.
- Probe C10/C11 executed with a 4k-char opaque blob: `reasoning_present=True`, blob present in chat JSON **and** counted once in `events.jsonl` + once in `chat/*.json` (2 verbatim copies per call); chat `usage` also shows F4 redaction.
- **Consequence:** the artifact cannot answer "why z=21?" (diagnosis had to infer from actions), and storage/duplication grows linearly with opaque reasoning size. Fidelity claim in `README.md:62-64` ("full provider response message (all fields…)") is currently honoured — any fix must update that claim deliberately.
- **Fix direction:** classify reasoning payloads (`reasoning_readable` + decoded text when a text field exists; else store sha256+length+format once, referenced between events/chat). Keep exactly-one-verbatim-copy rule. Update README/session summary wording in the same change.

#### Solution (architect, 2027-01-01) — group G8

Enrich a shallow copy in the benchmark recorder with `reasoning_present`/`reasoning_format`/`reasoning_readable` derived by the existing public `chat_history` helpers, so live-benchmark events carry the same labelling triad as chat artifacts. No reasoning payload is copied, moved, or de-duplicated (that boundary is #58’s). [full solution](solutions/34.md). G8 first PR, before #58 and after #32; must read solutions/58.md — #58 keeps these assignments verbatim.

### F6 [minor][production-readiness][confirmed] Exhausted transport retries are terminal for the whole episode, not a recoverable turn

- `roboarm/intent.py:309-320`: after `max_attempts` failures it raises `RuntimeError`. `roboarm/harness.py:491-496` recovers only `RuntimeError` starting `"model returned an invalid action:"`; every other `RuntimeError` (transport exhaustion, DNS, missing key) is re-raised and ends the episode, regardless of remaining `max_turns`.
- Probe D4 executed: plan `[RuntimeError("…request failed after 3 attempts"), DONE]` with `max_turns=3` → raised on turn 1, exactly 1 model call made.
- Live corroboration: diagnosis H6 / Run 2 T8 (REPORT.md:169-177, 52-55): 1 timeout (60.4 s) + 2 DNS failures → `terminal_error` at turn 8/12; a single transient DNS blip class kills an otherwise recoverable episode. Invalid model output by contrast gets a fresh observation + replan (`force_single`).
- **Consequence:** provider/network flakiness is indistinguishable from task failure in outcome accounting (`terminal_error`), episode cost already spent is wasted, and retry-budget semantics differ per failure class with no stated rationale in code.
- **Fix direction:** treat exhausted transport as a turn-consuming recoverable rejection (feedback + fresh observation next turn), optionally capped at N consecutive transport failures before terminal. Update outcome taxonomy/tests accordingly; human to decide the cap.

### F7 [minor][implementation][confirmed] `inference_s` in run summary excludes invalid-action turns

- `roboarm/harness.py:491-503`: on the invalid-action path (`:497` `reject_turn`, `:498-499` `continue`) control never reaches `inference_s = …` (`:502`) / `inference_total_s += inference_s` (`:503`), so that turn's model latency is dropped from the episode timing totals (perception time for the same turn *is* counted at `:464`).
- Probe H executed (two turns × 0.06 s scripted delay, first invalid): summary `inference_s = 0.071` (≈ one turn) while wall = 0.198 s and `model_requests = 2`; ≈0.12 s expected if both turns counted.
- **Consequence:** `summary.json`/`summary.md` timings understate inference whenever the (common) invalid-action recovery path fires; latency analysis built on these fields (e.g. timeout-policy recalibration) is biased.
- **Fix direction:** accumulate inference time in the `except` branch too (measure before `reject_turn`). Add a two-turn invalid-then-done timing test.

#### Solution (architect, 2027-01-01) — group G3

Accumulate the harness phase timer in the invalid-action `except RuntimeError` branch before `reject_turn`, so summary `inference_s` includes invalid-action turns (per-attempt and total latencies were already correct). One production line plus an invalid-then-done timing test. [full solution](solutions/36.md). Same G3 PR after #42 (read solutions/42.md); console output unchanged.

### F8 [minor][security/purity][confirmed] Done-rejection feedback discloses simulator target body ID derived from sim state, bypassing perception

- `roboarm/harness.py:514-520`: on a wrong-object done claim the harness computes `expected_visible_id = f"body-{target.body_id}"` from `sim.objects`/`scene.target_id` and puts `"task target is body-N"` into the feedback string, which `reject_turn` (`:444-451`) appends to `history` → next prompt's `recent_turns`. This is simulator truth injected into model-visible input (cf. skill §3: GT must score episodes, never inform them).
- Probe D3 executed: claimed `body-9` → history verbatim `rejected=completion claim named body-9; task target is body-5`. (In the probe the target was also perceived; when the target is occluded/absent from the summary, the feedback still reveals its body-ID mapping, which the segmentation-derived summary does not contain.)
- **Consequence:** small but real purity leak — one ID mapping per rejection; also teaches the model to expect body-ID answers rather than task-description grounding. Bounded scope (no coordinates) ⇒ MINOR.
- **Fix direction:** phrase rejection by task description ("the named object is not the task target; re-identify it from the latest sensor summary") without the expected body ID, or only name IDs already present in the current perceived list.

#### Solution (architect, 2027-01-01) — group G3

Gate the wrong-object done-rejection’s “task target is body-N” clause on the target being in the current observation: visible keeps the disclosed id, occluded/not-in-summary falls back to a generic re-observe/re-identify reason, always keeping the shared expected-goal suffix. The ratified final feedback formats for all four branches are tabulated in the solution §5. [full solution](solutions/38.md). Same G3 PR as #70 (constant-parameterised strings) — must read solutions/70.md; formats in ORCHESTRATION.md §5.

### F9 [minor][docs-sync/observability][confirmed] Manifest lacks runtime versions and policy provenance (env override vs default)

- `roboarm/run_logging/session.py:521-549` `create_run_logger` manifest: task/model/modalities/scenario/seed/git/endpoint host + `settings.model_request_policy` snapshot (`:46-61`) — no Python/PyBullet versions, no source flag for policy values. Probe E3 executed: manifest keys contain no version fields; policy snapshot has no `source` field. Diagnosis L9 notes the same gap.
- What works (probe E1/E2): env override `ROBOARM_MODEL_TIMEOUT_SECONDS=7` snapshots `timeout_seconds=7.0, worst_case_seconds=24.0`; invalid value snapshots `{"available": False, "error_type": "ValueError"}` with the offending value absent from the file. Per-turn traces also record the resolved policy (`intent.py:233-237`), which mitigates — but manifest readers still cannot tell defaults from overrides or reproduce the runtime stack.
- **Fix direction:** add `python_version`, `pybullet_version`, and a `source: "env"|"default"` (per-variable at most) to the policy snapshot; keep the never-leak-value property of E2.

#### Solution (architect, 2027-01-01) — group G5

Add presence-only per-variable `source: "env"|"default"` to the manifest policy snapshot via a new `settings` helper merged by the snapshot, keeping the never-leak-value property and the exact invalid-env error shape. Presence (not value comparison) is what distinguishes explicit-equal-to-default from default. [full solution](solutions/40.md). Same G5 PR as #15+#96, after #64’s session-fallback change — must read solutions/64.md, 15.md, 96.md.

### F10 [minor][implementation][confirmed] Caller `on_request` callback exceptions propagate through `intent`'s `finally` and crash the episode

- `roboarm/intent.py:360-364`: `on_request(request_trace)` is invoked in a `finally` block; any exception it raises replaces the return value/exception in flight. `roboarm/harness.py:393-399` calls the user's `on_request(trace)` after `_emit` (logger errors are swallowed by `_emit` `:337-354`, user-callback errors are not).
- Probe G executed: successful mocked response + `on_request` raising `RuntimeError("caller callback exploded")` → `choose_actions` raises that `RuntimeError` instead of returning the parsed action. In the harness that text does not start with the invalid-action prefix, so by `:495-496` it is terminal.
- **Consequence:** a buggy consumer callback (benchmark adapter printing/writing) kills an otherwise healthy episode — inconsistent with the module's own "logging failure must never crash an episode" invariant (`harness.py:356-370`), and it can mask the real model outcome.
- **Fix direction:** guard the callback invocation (catch, record into trace as `callback_error`, optionally re-surface as warning) in `intent.py` finally and/or harness `_recorder_on_request`; add a test that a raising callback still returns actions.

#### Solution (architect, 2027-01-01) — group G3

Guard both `on_request` layers — intent’s `finally` and the harness recorder — recording `callback_error` in the trace, warning, and preserving the model outcome and in-flight exception identity (`except Exception` only; process-control exceptions still propagate). The harness snapshots the trace before invoking the user callback so a mutating callback cannot rewrite the persisted artifact. [full solution](solutions/42.md). Same G3 PR, internally before #36; must read solutions/36.md, 38.md, 70.md. Its `callback_error` stays events-only (never promoted to chat by #15).

### F11 [minor][implementation][confirmed] Diagnostic `"fingertips"` are finger-joint origins, not tips — actively misleading at grasp depth

- `roboarm/harness.py:138-145`: `gt["fingertips"]` contains `link_pose()` world poses of gripper links 9/10 (joint origins). Diagnosis L1 (REPORT.md:223-229) + offline URDF AABB probe: at the two *successful* closes the logged values read +2.67/+3.67 cm **above** the cube top while true tips were ≈1.9–2.9 cm above the table (below the top) — tips extend ≈5.8 cm below those origins.
- **Consequence:** offline diagnosis (the stated purpose of this GT capture) inverts the quantity of interest exactly at the moment that matters; a reader concludes "closed above object" from successful grasps.
- **Fix direction:** rename current fields `finger_joint_origins`, and log per-finger AABB lowest point + tip-vs-nearest-object-top clearance (diagnosis L1/L5/L6 detail the needed fields). Logger-only change; no model-visible impact.

---

## Pre-existing issues #13 / #14 / #15 — re-verified still accurate (not refiled)

- **#13 (shape-invalid 200 records `ok`)** — still present. Probe B1: body `{"id":"x","usage":{}}` → `attempt_records=[{attempt:1, outcome:'ok', status_code:200, error:None}]` while raising `model returned an invalid action: 'choices'` (`roboarm/intent.py:270-276` appends `ok` before `body["choices"][0]` at `:325`). Malformed-JSON bodies correctly get `invalid_response` (`:262-269`, test at `test_intent_harness.py:129`) — but probe B3 shows they are **not retried** (1 urlopen call): the re-raise at `:269` exits the retry loop into the invalid-action path. Recorded as residual R1 below; schema fix remains #13's.
- **#14 (HTTP error bodies not captured)** — still present. Probe B2: mocked 401 with body `{"error":"bad key … quota"}` → record is only `HTTP 401: Unauthorized` (`intent.py:278-289` never reads `exc` body); body absent from trace. Note interaction with F3: if bodies are captured per #14's fix, sanitizer gaps in F3 must be closed first/in the same change.
- **#15 (grouped residuals)** — all three items still accurate: (1) choice-level fields beyond `message`/`finish_reason` dropped at `intent.py:325-328` (chat stores `finish_reason`/`response_id`/`usage`/`response_message`, `chat_history.py:125-131`; `system_fingerprint`/`logprobs` nowhere); (2) synthesized events still `system_prompt: None` (`harness.py:435`, summary truncated to ids at `:407-409`) — diagnosis confirms 0 occurrences in the 3 live runs; (3) `events.jsonl` flushed per event, never fsynced (`session.py:156-157`).
#### Solution (architect, 2027-01-01) — group G5

Promote the bounded fingerprint/choice fields into the chat artifact verbatim from the trace, keep synthesized events’ honest `system_prompt: null` but flag them (`synthesized_by_harness` + a summary count), and add best-effort per-event `os.fsync` (events file only) after flush in `RunLogger._append`. [full solution](solutions/15.md). Same G5 PR as #40+#96 (session `finish()` union); must read solutions/40.md, 96.md, and 42.md §2.1.


## Verified sound (with evidence)

- **Existing suite green:** 113/113 full, 61/61 assigned subset (commands above). No live calls in tests; clock/sleep mocked.
- **Zero GT capture without a recorder:** probe D1 — counting wrapper around `harness.capture_diagnostic_ground_truth` saw **0 calls** without `artifact_dir`, **2 calls** with it. Structural gate `harness.py:356-362` (`_diagnostic` returns `None` unless logger active); also covered by existing test `test_run_artifacts.py:619-639`.
- **Chat byte-equality (text parts):** probe C1/C2/C8/C9 — wire payload system content == trace `system_prompt` == chat artifact `request_messages[0]`; wire user-text part == trace `user_text` == chat artifact, all byte-identical. Image parts are sha256 references by design (`intent.py:175-186`, `chat_history.py:51-78`), not base64 — documented at `README.md:59-61`. Diagnosis verified the same on all 32 live calls incl. 64/64 image hashes.
- **Model-visible payload purity (main path):** `intent.py:121-141` summary is built solely from task + harness history strings + perception-derived objects/camera; `choose_actions` never receives the sim. `sim.py` result details fed back via history contain only EE error magnitude (`sim.py:162-163`, grep-verified), no object GT coordinates. Diagnostic GT flows only into `_emit(..., diagnostic=…)` (`harness.py:453-457,465-470,535-538,561-566`) and is stamped `not_model_visible` (`run_logging/diagnostics.py:15-22`). Exception: F8.
- **run_logging domain-free:** AST probe F — imports are stdlib + numpy + intra-package, except `session.py → ..settings` (plain constants/policy snapshot). No sim/perception/intent/harness imports, satisfying AGENTS.md §5/skill §5.2. Harness owns episode I/O and GT capture; CLI delegates to `run_episode` (`cli.py:56-71`); model defaults/timeout policy live only in `settings.py` (`settings.py:7-50`) — no scattered model IDs/timeouts found in `cli.py`/`harness.py`/`intent.py` (intent `:34-35` are aliases to settings values).
- **Timeout/retry policy mechanics:** frozen-dataclass validation with bounds (`settings.py:62-128`), env resolution naming the offending variable without leaking into manifest (probe E2), per-attempt records with latency/outcome/status (`intent.py:249-307`), retryable HTTP set `{429,500,502,503,504}` (`:290`), jittered backoff (`:40-42`), worst-case honestly labelled "per-attempt socket timeouts, not a total deadline" (`:311-316`; also `settings.py:33-36`, `README.md:25` — 183 s default verified in test `test_intent_harness.py:166-186`). Terminal-vs-actionable split is by design except F6.
- **Logging failure resilience:** `_emit` catches, closes, swaps to `NULL_LOGGER`, warns once (`harness.py:337-354`); logger-construction failure warns and episode continues unlogged (`:321-325`); existing tests `test_run_artifacts.py:786-797` + probe D1. `finish()` writes summary even on caller crash paths via harness `except` (`harness.py:592-603`; diagnosis Run 2 terminal crash still produced complete `episode_end`).
- **Manifest snapshot correctness:** probe E1 (env override reflected, worst-case recomputed), E2 (invalid env → `available:false`, type only). Endpoint recorded as host only, key env-name only (`session.py:539-547`).
- **Batching/recovery guardrails:** `force_single` after any rejection (`harness.py:498,511,521,531,546,574`), cleared only after a successful call (`:504`); batch size 1–5 and single-action `done` enforced in `intent.py:338-352`; prompt warns against blind batching (`:151-159`). Diagnosis H4 ruled batching out as a cause in the live sample.

## RESIDUAL (documented, no separate issues filed beyond F-items above)

- **R1** Malformed-JSON 200 is not retried (probe B3; `intent.py:269` re-raise exits loop) — harness invalid-action recovery mitigates at one-turn cost. Overlaps #13's schema fix area.
- **R2** Env bounds compose: at operator-set maxima (600 s × 10 attempts + 9 × 600 s backoff ceilings, `settings.py:48-50,124-128`) nominal worst case ≈ 3.2 h/turn despite the anti-hang comment; defaults (183 s) are sound. Operator-explicit, hence residual.
#### Solution (architect, 2027-01-01) — group G24

Add a combined `MODEL_REQUEST_WORST_CASE_UPPER_BOUND_SECONDS = 600.0` cap rejected in `ModelRequestPolicy.__post_init__`, so per-field maxima cannot compose to ~3.2 h/turn (a 60→600 typo gives 1803 s today vs 183 s default); per-field caps unchanged, stated in the settings comment and `.env.example`, with maxima-composition tests. [full solution](solutions/94.md). Individual PR after G5 (#40); must read solutions/40.md (error-shape consistency) and 53.md (settings region).

- **R3** `session.py:30-43` fallback hardcodes `muse-ember-1.1` etc. if `settings` import fails (pragma no-cover dead path) — duplication risk only on a path that cannot currently trigger.
- **R4** Events `sensor_summary` re-serialisation ≠ `user_text` bytes (sorted keys at `session.py:156`; diagnosis L9) — authoritative text preserved in `user_text`/`request_messages`, so diagnosis unaffected.
- **R5** `_enrich_image_parts` order-fallback (`chat_history.py:64-67`) can mislink `saved_path` if sha256 is missing/mismatched; live diagnosis verified 64/64 links, so latent only.
- **R6** Diagnosis logger gaps not separately filed (all RESIDUAL, see REPORT.md L3–L9): no per-object visibility metrics, images only `pre_action` (no post-action/batch-step), object GT centre+quaternion without AABB/top, no gripper-joint/contact geometry, no cost aggregation in summary, backoff sleeps not a field, console output not teed into artifacts, events-side `chat_request` image parts lack `saved_path`/`view`. F11 covers L1 (the actively misleading one) as MINOR.
#### Solution (architect, 2027-01-01) — group G5

Tee harness stdout into a `console.log` run artifact via a harness-owned `_Tee` under `redirect_stdout` for the episode (warn-and-continue on file errors, lifetime = episode), and record per-capture diagnostic times (list/count/max) alongside the episode total instead of only scalar `diagnostic_s`. Print contents themselves are unchanged. [full solution](solutions/96.md). Same G5 PR as #15+#40; must read solutions/15.md, 40.md, and 83.md (G6 documents final wording after).

- **R7** Batched gripper-close executes blind between images by design (prompt caution only, `intent.py:151-153`); diagnosis H4 found no instance in 32 calls.

## Not reviewed / assumptions

- `benchmarks/**` and `roboarm/evaluation.py` live adapters: not audited (settings-ownership spot-check limited to `cli.py`/`harness.py`); `perception.py` internals: purity traced only at the harness/intent interface; `sim.py` full physics: only `ActionResult.detail` strings grepped; other scenarios' goal coordinates not enumerated (two_object_sort (54,8) verified via manifest/diagnosis/tests); GUI path not exercised; coverage floor not run (audit makes no code change); live model behaviour taken from diagnosis artifacts, not re-run (paid allowance).
- Assumption: `master@84d835d` as given equals the worktree HEAD (verified `git log`); issue numbers #13/#14/#15 are the PR #7 follow-ups described in their bodies.

## Issues filed from this audit

One GitHub issue per BLOCKING/MINOR finding (F1–F11), deduped against open issues incl. #13/#14/#15 (referenced above, not duplicated). Each issue body links this file path on branch `agent/repo-audit-2027-01-01`.

- F1 → #30 · F2 → #31 · F3 → #32 · F4 → #33 · F5 → #34 · F6 → #35 · F7 → #36 · F8 → #38 · F9 → #40 · F10 → #42 · F11 → #43 (https://github.com/architgore050/robo-arm/issues/<n>)
