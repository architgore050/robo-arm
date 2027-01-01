# Audit 03 — Benchmarks + Evaluation

**Base:** `84d835d` (master) · **Branch:** `agent/repo-audit-2027-01-01` · **Date:** 2027-01-01
**Scope:** `benchmarks/` (`evaluation.py`, `live_evaluation.py`, `adapters.py`, `model_catalog.py`,
`smoke.py`, `converted/{libero,calvin,simpler}_agentic.py` + `common.py` + sidecar docs),
`roboarm/evaluation.py` scoring, and docs-sync for `docs/MODEL_EVALUATION.md` /
`docs/BENCHMARK_FAILURE_ANALYSIS.md`. Upstream checkouts under `benchmarks/upstream/` were assessed
only for dependency/failure modes (they are absent in this worktree and git-ignored); upstream code
was not audited.
**Method:** full reads of in-scope files; greps for hardcoded model IDs / timeout literals / upstream
imports / `run_episode` callers; executed test suite, smoke, `--help` for every runner, a small
offline native run, and fake-`episode_runner` probes (`/tmp/opencode/probe_bench{,2,3}.py`) exercising
scoring, Wilson intervals, retry accounting, modality gating, termination classification, catalog
failure handling, and adapter bounds. No live model calls were made.

**Verdict (area):** not mergeable as a scoring source of truth until B1 is fixed — success
denominators are sound, but the live failure taxonomy in `summary.json` systematically
misclassifies the commonest terminal errors. 7 MINOR findings follow; most are drift/robustness
risks rather than live defects (the current constants happen to match their sources).

## Findings

### BLOCKING

#### B1 [implementation/benchmark-quality][confirmed] `benchmarks/live_evaluation.py:67-83` — termination classification mislabels exhausted HTTP/transport errors (and budget exhaustion) as timeouts/other causes

`_termination_category` substring-matches in priority order: `"timeout"/"timed out"` →
`inference_timeout` *before* the `"http "/"connection"/"urlopen"` transport branch (lines 71-74),
and `"did not complete"/"max_turns"` → `action_budget_exhausted` *last* (lines 81-82). Since
PR #8, every exhausted-request error string produced by `roboarm/intent.py:309-320` embeds a
budget parenthetical containing the words "per-attempt timeout 60s", so *all* exhausted
HTTP/DNS/connection-reset failures match the timeout branch first. The harness max-turns error
(`roboarm/harness.py:588-591`) additionally appends "; last rejected decision: …", so a
budget-exhausted episode whose last rejection mentions a move/IK failure, a completion claim, or
an invalid action is classified as that rejection instead of `action_budget_exhausted`.

Evidence (probe, exact intent-format strings):
```
http503_exact -> inference_timeout
dns_exact     -> inference_timeout
conn_exact    -> inference_timeout
budget_with_move_failed_feedback      -> simulator_action_failure   (expected action_budget_exhausted)
budget_with_completion_feedback       -> verification_failure       (expected action_budget_exhausted)
budget_with_invalid_feedback          -> invalid_model_action       (expected action_budget_exhausted)
```
A fake matrix probe (1 success, 1 timeout, 1 budget+move-feedback, 1 HTTP 400) confirmed the
denominator and success rate were correct (`0.25`, Wilson computed correctly) while seeds 2–3
carried the wrong `termination` values into `summary.json`.

Consequence: `docs/MODEL_EVALUATION.md:55-56,78-79` makes the termination/error class a primary
reported measure ("Each episode has a JSONL detail row with its error class"). As shipped, a
campaign summary overcounts `inference_timeout` and undercounts provider transport errors and
budget exhaustion — exactly the distinction `docs/BENCHMARK_FAILURE_ANALYSIS.md:17,21` says must
be kept ("Timeout-terminated episodes are censored by infrastructure… Measure transport
separately"). Policy decisions (e.g. raising timeouts again) taken from `termination` counts
would be based on corrupted accounting. Mitigating fact: per-attempt `outcome` values in the raw
`attempt_records` events (`roboarm/intent.py:283-303`) remain correct, so historical artifact
data is recoverable by re-derivation; the aggregated classification is what's wrong. Success
rates/denominators are unaffected.

Fix direction: classify on structured signals, not free-text order — e.g. check the
budget-exhausted prefix ("model did not complete within") *first*, match the intent verb
("timed out after" vs "failed after"/"(HTTP nnn)") instead of the bare word "timeout", or strip
the budget parenthetical before matching; ideally propagate the harness `outcome_kind` /
intent per-attempt outcomes. Add regression tests using the exact intent error strings for
timeout, DNS, HTTP 503, HTTP 400, and budget-exhausted-with-feedback (none exist today:
`tests/test_live_evaluation.py` asserts only the generic `"bad model response"` path).

#### Solution (architect, 2027-01-01) — group G7

Propagate a structured `outcome_kind` from intent through harness to the live runner so `_termination_category` classifies by recorded outcome (budget prefix first, transport tokens only as fallback with the budget parenthetical stripped), instead of substring-matching three producers’ free text. Category vocabulary and artifact schema are unchanged. [full solution](solutions/49.md). Critical, first PR of G7; must read solutions/51.md, 52.md, 50.md, 55.md, 57.md and 42.md (trace-shape interplay).

### MINOR

#### M1 [production-readiness/modality][confirmed] `benchmarks/live_evaluation.py:319-323,387` + converted CLIs — RGB gate trusts a caller-asserted label; converted runners accept arbitrary `--model`

`run_live_matrix` decides image input by substring-scanning the caller-supplied
`modality_by_model` label (`"image" in … or "rgb" in …`), and the converted CLIs
(`libero_agentic.py:146,156-158`, `calvin_agentic.py:168,176-181`, `simpler_agentic.py:151,163-167`)
pass any `--model` string through with a hardcoded `"rgb+sensor_summary"` modality and no
catalog/`settings.supports_image` check. Probe: modality label `"not_rgb_at_all"` was accepted
(substring "rgb") and recorded as the episode modality. The primary CLI path
(`live_evaluation.py:460-503`) *is* properly gated (catalog-filtered `supports_image`, text-only
rejected — verified), so this is an enforcement gap on the secondary paths, not the main campaign
runner. Also note the explicit-`--model` text-only branch at `live_evaluation.py:471-476` is dead
(`by_id` is built from the already image-filtered list), so a text-only explicit model gets the
misleading "not a current free model; use --include-muse" error rather than the text-only one.

Consequence: per `AGENTS.md` (VLA matrices must include RGB; text-only models excluded from
capability rankings; label modality in every report), a converted-probe run launched with a
text-only `--model` would produce artifacts/manifests claiming `rgb+sensor_summary` input for a
model that never received valid image input. The provider would likely 400 the image payloads,
so the realistic harm is mislabelled failures rather than false successes.

Fix direction: whitelist exact modality labels (or take a boolean `supports_image` +
validated-against-catalog/settings at the CLI layer) and validate `--model` in the converted
CLIs the same way `live_evaluation.main` does (`MODEL` via `settings`, others via catalog
`supports_image`).

#### Solution (architect, 2027-01-01) — group G7

Replace substring modality trust with an exact label whitelist in `run_live_matrix` and validate `--model` (default-model shortcut, else catalog `supports_image`) at every converted CLI via one shared helper, exiting 2 before any artifacts on text-only/unknown models. The matrix whitelist is defense-in-depth behind the CLI boundary. [full solution](solutions/50.md). Same G7b PR as #51+#52 under the combined main() sequence (ORCHESTRATION.md §6); must read solutions/51.md and 52.md.

#### M2 [production-readiness][confirmed] `benchmarks/live_evaluation.py:460`, `benchmarks/model_catalog.py:30-57` — catalog discovery failure aborts even `--include-muse` runs; no preflight (failure-analysis recommendation 3 unimplemented); fragile catalog parsing

`main()` calls `discover_free_models()` unconditionally with no exception handling. Probe
(monkeypatched `URLError`): `live.main()` with `--include-muse` raised the raw `URLError`
traceback — the explicit Muse candidate (which does not need the catalog) was never built.
`parse_catalog` also raises bare `KeyError` on an entry missing `"id"` (probe-confirmed), and
`docs/BENCHMARK_FAILURE_ANALYSIS.md:23` recommendation 3 (preflight DNS/endpoint, stop and report
infrastructure unavailable) has no implementation anywhere in `benchmarks/`.

Consequence: a DNS/catalog outage — the exact failure that censored 2/21 episodes in the
2026-12-31 run — kills a paid Muse campaign at startup with a traceback instead of a clean
"infrastructure unavailable", and there is no endpoint preflight before simulator rollouts begin.

Fix direction: catch discovery/`URLError` failures, degrade the free-model list to empty with a
clear warning when an explicit/`--include-muse` model was requested, `parser.error` otherwise;
validate catalog entries defensively (skip entries without `id`/prices instead of `KeyError`).

#### Solution (architect, 2027-01-01) — group G7

Make catalog parsing skip malformed entries defensively, catch discovery failure in `main()` (degrade to empty free list with a warning only when an explicit/Muse model was requested, otherwise infrastructure-unavailable `parser.error` before any estimate), and reuse the catalog fetch as the honestly-labelled preflight. The library stays honest; the CLI degrades. [full solution](solutions/51.md). Same G7b PR as #52+#50 (§6 sequence); must read solutions/52.md and 50.md. CATALOG_URL relocation belongs to #53 later.

#### M3 [production-readiness/cost][confirmed by trace] `benchmarks/live_evaluation.py:460,478-485,510-515` — default matrix size is whatever the live catalog returns; no cap, confirmation, or price estimate

With no `--model`, the runner enrolls *every* free image-capable catalog model (currently zero
per docs, so today's default + `--include-muse` = 21 episodes). If the catalog later lists, say,
15 free vision models, the default run silently becomes 15×21 episodes × up-to-12 turns. The
runner prints `max_policy_calls` (line 510-512) but takes no confirmation and has no
`--max-models`/budget cap; catalog/settings prices (`ModelCandidate.input_price/output_price`,
`MODEL_INPUT_PRICE`) are stored and never used for an estimate. `--repeats`/`--max-turns` are
likewise unbounded above (operator-set, so lower risk).

Consequence: campaign cost/time is coupled to a third-party catalog's contents, not to an
operator-approved budget — contrary to the `AGENTS.md`/skill expectation to state model+modality
and get authorization before paid/large campaigns (the `--include-muse` opt-in for the one paid
model is the existing, good guard).

Fix direction: cap enrolled models by default (e.g. require explicit `--model`/`--include-muse`
selection, or a `--max-models` with a printed estimate and confirmation when the count grows).

#### Solution (architect, 2027-01-01) — group G7

Add `--max-models` (default 3, default-discovered enrollment only) and `--yes`, print an always-on pre-run estimate (episodes/calls/attempts/worst-case time plus verbatim candidate prices), and gate over-cap default enrollment with a deterministic `parser.error` — never silent truncation or an interactive prompt. [full solution](solutions/52.md). Same G7b PR as #51+#50 (§6 sequence); must read solutions/51.md and 50.md.

#### M4 [architecture/docs-sync drift][confirmed] duplicated constants that must be kept in sync by hand

- `benchmarks/live_evaluation.py:440-441,505-508` hardcodes the seven scenario names twice
  instead of `scenario_names()` (used correctly in `benchmarks/evaluation.py:111,120`). They
  match today; adding/renaming a scenario would silently drop it from the "full suite"
  (docs claim `MODEL_EVALUATION.md:19-20,67`).
- `benchmarks/live_evaluation.py:372` hardcodes `"prompt_version": "bounded-rgbd-next-action-v2"`
  in every manifest instead of importing `roboarm.intent.PROMPT_VERSION` (currently equal).
- `benchmarks/model_catalog.py:13` hardcodes the provider catalog URL outside
  `roboarm/settings.py`, contrary to settings ownership of provider URLs (`AGENTS.md`,
  skill obligation 2).
- Golden/oracle tolerance `3.0` cm is re-literalised in `libero_agentic.py:26`,
  `calvin_agentic.py:94`, `simpler_agentic.py:108` instead of referencing the verifier default
  (`roboarm/verification.py:20`); tests assert the literal `3.0`, not equality with the oracle.

Fix direction: import the single sources (`scenario_names()`, `PROMPT_VERSION`, a settings
catalog-URL constant, verifier tolerance) so drift is impossible rather than tested-for.

#### Solution (architect, 2027-01-01) — group G17

De-duplicate benchmark-side constants by importing the RoboArm-owned sources: `scenario_names()`, `PROMPT_VERSION` (function-local import), `CATALOG_URL` moved beside `BASE_URL` in `settings.py`, and the strict tolerance from `verification.py` in all three converted adapters. All values byte-identical; literal-pinning tests are deleted rather than made tautological. [full solution](solutions/53.md). Last benchmarks PR (G17), after G2/G3/G7/G25; the constant name is STRICT_PLACEMENT_TOLERANCE_CM (adopted from G3 — read solutions/70.md, 23.md, 51.md, 56.md).

#### M5 [docs-sync][confirmed] `docs/MODEL_EVALUATION.md:91-93` — artifact spec says PNG frames; the live runner writes `.npz`

The saved-artifacts spec requires "each RGB frame as PNG … (the PNG is stored separately)", but
`EpisodeArtifacts.record_observation` (`benchmarks/live_evaluation.py:148-159`) writes compressed
`.npz` arrays (`rgb`/`depth_m`/`segmentation_ids`) and no PNG. (The harness run-logger path can
write PNGs, but the live-matrix default runner at lines 329-341 passes no `artifact_dir` to
`run_episode`, so live campaigns get `.npz` only.)

Fix direction: update the doc to say `.npz` (or make the writer emit PNGs); one canonical
description of live artifacts in `MODEL_EVALUATION.md` and `benchmarks/README.md`.

#### Solution (architect, 2027-01-01) — group G13

Rewrite the MODEL_EVALUATION artifact spec to describe the benchmark writer’s actual `.npz`+JSON layout (metric depth/segmentation, both views), distinguishing the CLI run logger’s PNG behaviour in one sentence. No writer change and no duplication of PNGs that would double image storage for zero new information. [full solution](solutions/54.md). Same G13 PR as #63 (two commits, per-file order preserved); after #23’s migration note lands in the same file.

#### M6 [implementation][confirmed by trace] `benchmarks/live_evaluation.py:366` — paired-task guarantee is recomputed per model, not enforced

The docstring promises "The same scenario, seed, variation, and task are passed to every model"
(line 301), but `task_factory(scenario, seed)` is re-invoked inside the per-model loop. All
in-repo factories are deterministic (`make_scenario`-based), so pairing holds today; a
nondeterministic factory would silently break pairing with no error.

Fix direction: memoise tasks per `(scenario, seed)` before the model loop so the guarantee holds
by construction.

#### Solution (architect, 2027-01-01) — group G7

Memoise `task_factory` per `(scenario, seed)` in a local dict built once before the model loop, so the same-task-to-every-model pairing holds by construction for any factory, not just today’s deterministic ones. Manifests read the cached string; loop shape otherwise unchanged in this issue. [full solution](solutions/55.md). Same G7c PR as #57 (one loop rewrite) — must read solutions/57.md and 49.md.

#### M7 [tests/architecture][confirmed] `benchmarks/converted/simpler_agentic.py:113-122` — `run_case` has no injectable `episode_runner` (unlike LIBERO/CALVIN); its test asserts a mock seam

LIBERO (`libero_agentic.py:105`) and CALVIN (`calvin_agentic.py:112`) accept `episode_runner`;
SIMPLER's `run_case` does not, so the only offline test route is patching
`benchmarks.converted.simpler_agentic.run_live_matrix` and asserting call kwargs
(`tests/test_converted_simpler.py:43-69`) — an implementation-seam assertion (skill tests lens)
that cannot exercise the real matrix→golden-sidecar path end to end.

Fix direction: add `episode_runner=None` passthrough to SIMPLER `run_case` (mirroring the other
two) and rewrite the test against a fake runner like `test_converted_libero.py:38-64`.

#### Solution (architect, 2027-01-01) — group G25

Add the missing keyword-only `episode_runner` passthrough to SIMPLER’s `run_case` (mirroring LIBERO/CALVIN) and rewrite its test from mock-kwargs assertions to a fake-runner end-to-end run through the real matrix and golden writing. `main()` is unchanged. [full solution](solutions/56.md). Individual PR; read solutions/57.md (disjoint LIBERO work, same G7c train) and 53.md (later tolerance import in this file).

### RESIDUAL (grouped)

- **R1 adapter NaN bounds bypass** — `benchmarks/adapters.py:89-97`: `delta_xyz_action` validates
  the delta but not `current_cm`; probe returned `Action(x_cm=nan, …)` for a NaN current point
  (NaN comparisons are False, so the workspace check passes). Same shape for non-finite
  `WorkspaceTransform` origin/scale (lines 25-32; zero scale silently collapses to origin).
  Callers in-repo pass finite sim state, so impact is latent. Verified by probe, likely-only
  relevance.
- **R2 interrupted campaigns lose the aggregate** — `run_live_matrix` writes `summary.json` only
  after the full loop (`live_evaluation.py:420-430`); a `KeyboardInterrupt`/hard crash mid-matrix
  (BaseException is not caught, line 404 catches `Exception` only) leaves per-episode
  `result.json` files but no summary and no resume. Acceptable for 21-episode pilots; worth a
  periodic/partial summary if matrices grow.
- **R3 small duplications/dead branches** — `libero_agentic.py:111` modality else-branch is
  unreachable (non-image raises at line 107-108); LIBERO writes `golden.json` by hand
  (lines 134-136) instead of using `converted/common.write_golden_sidecars` like CALVIN/SIMPLER;
  `benchmarks/README.md` has two consecutive "## Adapter smoke check" headings (lines 41, 54),
  the first actually describing native evaluation; README line 67 says upstream checkouts "are
  present locally" — false on a fresh clone/worktree (absent here), though no code depends on them.

#### Solution (architect, 2027-01-01) — group G7

Three residuals in one design: fail-fast finiteness validation in the adapters transform/action helpers, periodic plus finally-written partial `summary.json` with the in-flight episode finished as aborted on BaseException/KeyboardInterrupt, and LIBERO dead-branch/helper/README-heading cleanup. Interruption propagates; it is never swallowed or converted. [full solution](solutions/57.md). Same G7c PR as #55 (combined loop contract in ORCHESTRATION.md §6); must read solutions/55.md and 49.md.

## Verified sound

- **Scoring denominators (native):** `benchmarks/evaluation.py:52-104` validates non-empty,
  duplicate-free scenarios/seeds, finite variation, positive `max_actions`, and keeps every
  failed episode in the denominator (`successes/count`, no filtering). A mocked-matrix test and
  a live offline run (`--repeats 2 --seed-start 20 --variation-cm 2` → `10/14`, failures retained
  with details) confirm it. `roboarm/evaluation.py:57-106` outcome stages
  (grasped/released/placed/terminated, budget-exhausted, invisible-target, rejected-action
  traces) are consistent.
- **Wilson intervals:** formula at `live_evaluation.py:258-267` reproduces the documented table
  exactly (probe: 3/21 → 5.0–34.6%, 1/3 → 6.1–79.2%, 0/3 → 0–56.2%). No zero-denominator path:
  empty matrices are rejected (lines 308-315) and group rows are non-empty by construction.
- **Retry accounting:** `EpisodeArtifacts.record_model_event` (line 184) correctly prefers
  `retry_count` and falls back to `attempts-1`; probe matrix recorded 3 retries per episode for
  events `{attempts:3,retry_count:2}` + `{attempts:2}` and counted requests/accepted actions
  correctly. Benchmark code contains **no** model timeout/retry literals post-PR #8 (only the
  15 s catalog fetch at `model_catalog.py:54` and 2 s `git rev-parse` at `live_evaluation.py:57`);
  policy consumption is via `roboarm.settings`/`intent` as required. No hardcoded model IDs in
  benchmark code (grep: only docs/help text; code imports `MODEL`/catalog candidates).
- **Harness ownership:** every runnable benchmark path calls `roboarm.harness.run_episode`
  (`live_evaluation.py:331-341` default runner; `calvin_agentic.py:131-144`); converted adapters
  inject runners into `run_live_matrix` rather than hand-rolling episodes. Native
  `benchmarks/evaluation.py` is the scripted offline baseline and correctly does not call models.
- **Seed determinism/pairing:** scenes are `random.Random((seed,name))`-derived
  (`roboarm/scenarios.py:66`); the live matrix iterates models×scenarios×seeds in caller order
  with a fresh session id per episode (probe: 4 distinct session ids, identical task strings).
- **Modality gate (main CLI):** `live_evaluation.main` filters catalog candidates to
  `supports_image`, rejects text-only explicit models, and `run_live_matrix` raises for
  `sensor_summary_only` labels (probe-confirmed) — the documented campaign path complies with the
  AGENTS.md RGB-only rule (see M1 for the secondary-path gap).
- **Converted-adapter honesty:** all three adapters state "not an official … score" in module
  docstrings, CLI output, README, and golden sidecars (`official_libero_score: False`,
  `official_calvin_score: False`, SIMPLER `surrogate: True` + conversion note); unsupported tasks
  are rejected with explicit reasons (LIBERO articulated/multi-stage, CALVIN non-lift, SIMPLER
  drawer/deformable/stacking lists) and covered by tests. Golden target/goal/tolerance values
  match the current native scenes and the 3 cm verifier tolerance (checked against
  `make_scenario` output in tests). Historical text-only smoke reports are labelled "Excluded".
- **Artifact writing (happy path):** per-episode `manifest.json`/`events.jsonl`/`result.json`
  plus run `summary.json`; model events are screened for credential-shaped keys
  (`live_evaluation.py:168-185`, tested); `mkdir(exist_ok=False)` prevents silent overwrite.
- **Upstream independence:** no file under `benchmarks/` imports any upstream package (grep);
  with `benchmarks/upstream/` entirely absent, the full test suite, `benchmarks.smoke` (3 camera
  adapters OK), and all `--help`s pass — failure mode when absent is "nothing breaks", which is
  correct for bridges that only *describe* upstream interfaces.
- **Docs timeout/matrix claims:** `MODEL_EVALUATION.md:19-27` (7 scenarios × 3 seeds × ≤12 turns,
  60 s/3-attempts default) matches current `main()` defaults; the 20 s figure at line 105 is
  explicitly the dated 2026-12-31 historical run, and `BENCHMARK_FAILURE_ANALYSIS.md:39`
  correctly records the unmeasured 60 s recalibration. Historical Wilson/count tables recompute
  correctly (above).

## Executed checks

- `.venv/bin/python -m unittest tests.test_live_evaluation tests.test_benchmark_evaluation tests.test_benchmark_adapters tests.test_converted_libero tests.test_converted_calvin tests.test_converted_simpler tests.test_evaluation_suite -v` → **31 tests OK** (1.4 s).
- `.venv/bin/python -m unittest discover -s tests` → **113 tests OK** (5.3 s), exit 0.
- `.venv/bin/python -m benchmarks.smoke` → OK ("camera adapters OK: 3", action mappings OK).
- `--help` exit 0 for `benchmarks.evaluation`, `benchmarks.live_evaluation`,
  `benchmarks.converted.{libero,calvin,simpler}_agentic`.
- Offline native run: `benchmarks.evaluation --repeats 2 --seed-start 20 --variation-cm 2` →
  10/14 successes, per-scenario denominators retained.
- Probes `/tmp/opencode/probe_bench.py`, `probe_bench2.py`, `probe_bench3.py` (fake runners,
  exact intent error strings, Wilson recomputation, catalog-failure injection, adapter NaN
  inputs) — results quoted in findings above.

## Not checked

- Upstream LIBERO/CALVIN/SIMPLER/ManiSkill code and whether the converted `source_task_id` strings
  and CALVIN source instructions faithfully match the upstream task lists (checkouts absent;
  lineage is asserted in comments only). Adapter *shape* compatibility with real upstream
  policies was not exercised — by design there is no such execution path.
- Live catalog contents, credentials, provider behaviour, and any actual model campaign
  (no live calls made, per review rules); catalog parsing was tested only with synthetic payloads.
- `roboarm/intent.py` internals beyond the error-string/policy contract consumed by benchmarks
  (covered by the intent audit area; open issues #13/#14 overlap there, not here).
- Whether prices in `settings.py` still match the provider (cost figures are not consumed by
  benchmark code — see M3).
- Historical artifact directories referenced in docs (git-ignored, not present in this worktree);
  historical numbers were recomputed arithmetically, not re-derived from raw traces.
