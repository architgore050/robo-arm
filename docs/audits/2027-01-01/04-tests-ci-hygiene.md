# Audit 04 — Tests, CI, and Repo Hygiene

- **Base:** `master` @ `84d835d` (worktree branch `agent/repo-audit-2027-01-01`)
- **Date:** 2027-01-01
- **Scope:** `tests/test_*.py` (15 files, 113 tests), `.github/workflows/ci.yml`,
  `.gitignore`, `requirements.txt`, `.editorconfig`,
  `.github/pull_request_template.md`, `.github/CODEOWNERS`, `AGENTS.md`
  build/test command accuracy.
- **Lenses:** tests (behaviour vs trivia, mock fidelity, env-leak discipline,
  determinism/flakiness); production-readiness/regression measurement
  (coverage floor); CI correctness; repo hygiene/secrets.
- **Verdict (audit):** no BLOCKING findings. The suite is green, deterministic,
  fast (no test >0.79 s), and coverage-sensitive CI landed in PR #9 works.
  8 MINOR findings filed as GitHub issues (links in §Issues filed).
  Residuals are documented only.

## Executed checks (exact commands and results)

Interpreter throughout: `/home/archit-gore/projects/robo-arm/.venv/bin/python`,
`cwd=/tmp/opencode/robo-arm-audit` (linked worktree).

| Check | Command | Result |
|---|---|---|
| Full suite | `python -m unittest discover -s tests -v` | **113 tests OK in 5.225 s** (real 5.396 s) |
| Per-test timing | inline `unittest` runner timing each test | slowest 0.79 s (`test_catalog_scenarios_…`); **0 tests >2 s** |
| Skips/xfail | grep `skip\|SkipTest\|expectedFailure\|xfail` in `tests/` | no skips/xfail (2 hits are method names containing "skip") |
| Standalone files | `python -m unittest tests.test_run_artifacts` / `test_intent_harness` / `test_cli_live` | all OK alone (27 / 17 / 11 tests) — no order dependence found |
| CI smokes (local repro) | `compileall -q roboarm benchmarks tests`; `roboarm.cli --help`; `benchmarks.evaluation --help`; `benchmarks.live_evaluation --help`; `benchmarks.smoke` | all exit 0 |
| AGENTS CLI example | `python -m roboarm.cli --scenario four_object_clutter --seed 4 --variation-cm 2` | exit 0 (`success=True … placed within tolerance`) |
| Coverage (isolated) | `pip install --target /tmp/opencode/coverage-audit "coverage>=7,<8"` (→7.18.1), then `coverage run --source=roboarm,benchmarks -m unittest discover -s tests`, `coverage report -m`, `coverage report --fail-under=80` | **TOTAL 84%** (2340 stmts, 378 miss); `--fail-under=80` exit 0 |
| Polluted env | `ROBOARM_MODEL_TIMEOUT_SECONDS=7.5 ROBOARM_MODEL_MAX_ATTEMPTS=2 ROBOARM_MODEL_BACKOFF_BASE_SECONDS=0.25 ROBOARM_MODEL_BACKOFF_MAX_SECONDS=4 OPENCODE_SESSION_ID=… OPENAI_API_KEY=… python -m unittest discover -s tests -v` | **exit 1 — 2 FAIL** (see M1); shell `PIPESTATUS` initially masked this, re-run with stderr redirected confirmed |
| CI history | `gh pr checks 7/8/9/10`, `gh run list --limit 8` | PR #9 first run 3m41s (cold PyBullet sdist build); PR #7/#8/#10 and master pushes 23–49 s, all green — pip cache effective after first run |
| YAML parse | isolated `pyyaml` target, `yaml.safe_load(.github/workflows/ci.yml)` | parses; upload step carries `if: always()` |
| `.gitignore` probes | `git check-ignore -v` matrix (~30 paths) | see M3 / verified-sound |
| Tracked files | `git ls-files` (65 files) | no `.env`, `artifacts/`, `benchmarks/upstream/`, caches tracked; only `.env.example` |
| Secret history scan | `git log --all -p` scanned for `sk-ant-`, `sk-proj-`, generic `sk-…{20,}`, `AKIA…`, `ghp_…`, `github_pat_…`, PEM headers, `OPENAI_API_KEY=` real values | **0 real credentials.** One generic `sk-…` hit is the obvious test fixture at `tests/test_run_artifacts.py:26`; `OPENAI_API_KEY=` occurs only as the `your-api-key-here` placeholder in `.env.example` (value not reproduced here) |
| Requirements vs installed | `pip show pybullet numpy` | installed `pybullet 3.2.7`, `numpy 2.6.0` — exact match with `requirements.txt:1-2` |

### Measured coverage (coverage 7.18.1, local, `--source=roboarm,benchmarks`)

| Module | % | Miss | Note going below/near floor |
|---|---:|---:|---|
| **TOTAL** | **84%** | 378/2340 | floor 80 → headroom ≈4 pts (≈96 statements) |
| `roboarm/harness.py` | 82% | 64/355 | thinnest critical module; miss incl. `main()` (615–654) and lifecycle/diagnostic branches |
| `roboarm/run_logging/` (aggregate) | 88% | 58/476 | `session.py` 88%, `sanitize.py` 83%, `chat_history.py` 90%, `media.py` 92%, `diagnostics.py` 100% |
| `roboarm/intent.py` | 92% | 16/191 | |
| `roboarm/cli.py` | 87% | 7/54 | miss 43–50, 105, 126 |
| `roboarm/sim.py` | 96% | 5/135 | |
| `roboarm/perception.py` | 95% | 2/43 | |
| `roboarm/settings.py` | 94% | 7/118 | |
| `benchmarks/live_evaluation.py` | 68% | 99/305 | miss concentrated in `main()` tail 436–547 |
| `benchmarks/converted/{calvin,libero,simpler}_agentic.py` | 67% / 71% / 64% | 23/21/23 | mostly `main()`/script tails |
| `benchmarks/smoke.py` | **0%** | 41/41 | exercised by CI step `benchmarks.smoke` **outside** coverage; excluding it total is 85.3% |

### CI timing / cache facts

Cold run (PR #9, first): 3m41s — dominated by the PyBullet 3.2.7 sdist build
(no cp312 wheel; see `ci.yml:41-46` comment). Warm runs with the
`setup-python` pip cache (`cache-dependency-path: requirements.txt`,
`ci.yml:30-31`): 23–49 s. `timeout-minutes: 30` (`ci.yml:19`) leaves ample
cold headroom.

## MINOR findings

### M1 [minor][tests][confirmed] PR #8 env shield is class-local; polluted `ROBOARM_MODEL_*` breaks 2 run-artifact tests

- `tests/test_intent_harness.py:46-58` shields its tests with
  `patch.dict(os.environ, {name: "" for name in policy_vars})` in `setUp`.
  No equivalent shield exists in `RunArtifactsTests`, which asserts default
  policy values: `tests/test_run_artifacts.py:350-354`
  (`timeout_seconds == 60.0`, `max_attempts == 3`, `worst_case_seconds == 183.0`)
  and `:408-417` (overrides only `ROBOARM_MODEL_TIMEOUT_SECONDS=5` but asserts
  `worst_case_seconds == 18.0`, which also depends on ambient
  attempts/backoff vars).
- **Evidence (executed):** polluted-env run above → exit 1,
  `FAILED (failures=2)`: `test_manifest_policy_reflects_env_override`
  (`10.25 != 18.0`) and `test_recorder_writes_manifest_images_chat_events_and_summary`
  (`7.5 != 60.0`). All 17 intent-harness tests passed under the same env.
  A developer who uncomments the documented overrides in `.env.example:3-8`
  with non-default values (or exports them) gets a red local suite while CI
  stays green — the failure class PR #8 fixed for one class only.
- **Fix:** hoist the 4-var shield into a shared test base/`setUp` for
  `RunArtifactsTests` (or `patch.dict` the complete policy env in both tests,
  as `test_manifest_policy_reflects_env_override` already does for one var).

#### Solution (architect, 2027-01-01) — group G20

Mirror the PR #8 env shield verbatim in `RunArtifactsTests.setUp` (empty-string `patch.dict` over the four `ROBOARM_MODEL_*` policy vars), protecting every manifest-policy assertion from shell env or a CWD `.env`. One file, ~15 lines, tests-only. [full solution](solutions/37.md). Wave-A individual PR; later G5/G6 writers editing this class must preserve the shield.

### M2 [minor][ci][confirmed] Coverage artifacts are generated only on the success path; `if: always()` on upload publishes nothing after a test failure

- `.github/workflows/ci.yml:79-84` (report + XML generation) has no `if:`,
  so it runs only when all prior steps succeeded. The upload step
  (`ci.yml:86-94`) **does** carry `if: always()` — the PR #9 review minor is
  fixed at the upload step itself — but when tests or compileall fail,
  `coverage.xml`/`coverage-report.txt` are never created and the always-run
  upload falls through to `if-no-files-found: warn` with no artifact,
  exactly when the coverage data would be most useful.
- **Fix:** add `if: always()` to the coverage-report step (coverage data
  exists after a failed test run), keeping the `--fail-under=80` assertion
  after XML generation so a threshold failure still uploads.

#### Solution (architect, 2027-01-01) — group G11

Split coverage generation from the threshold: generate artifacts under `if: always()` with no-data tolerance, keep the existing always() upload, and run `--fail-under` only in a separate success-only step — so a test failure publishes partial artifacts instead of nothing. Floor value and denominator untouched in this PR. [full solution](solutions/39.md). G11 first PR (structure), before #44 — must read solutions/44.md and 64.md (SHA pins land before both).

### M3 [minor][hygiene][confirmed] `build/` and `dist/` in `.gitignore` are unanchored (PR #9 review minor still open)

- `.gitignore:11-12`. Proven by probe: `src/build/x`, `src/dist/x`,
  `roboarm/build/keep.py`, `docs/dist/x.html`, `data/build/keep.py` are all
  ignored. Any future legitimate `build/`/`dist/` directory in a package
  would be silently untrackable. No existing open issue covers this
  (open issues are #13–#15, intent/run-logging only); this extends, and does
  not duplicate, the PR #9 review minor.
- **Fix:** anchor to `/build/` and `/dist/` (repo root has no packaging
  config, so anchoring is safe), or drop both lines.

#### Solution (architect, 2027-01-01) — group G16

Anchor the packaging ignores to `/build/` and `/dist/` so nested directories named build/dist (e.g. under docs/ or benchmarks/upstream/) are trackable again, while future root packaging outputs stay ignored. Two characters, lines stay in place. [full solution](solutions/41.md). Same G16 config PR as #102+#99; must read solutions/102.md and 99.md.

### M4 [minor][production-readiness][confirmed] Coverage floor headroom is thin and the denominator counts a 0% script CI runs outside coverage

- Floor is 80% (`ci.yml:84`); measured 84% (headroom ≈96 statements).
  `benchmarks/smoke.py` contributes 41 missed statements at 0% although CI
  runs it outside `coverage run` (`ci.yml:70-71`); `harness.py` at 82% is
  the thinnest critical module (64 misses incl. the whole `main()` at
  `roboarm/harness.py:615-654`, which duplicates CLI arg handling untested);
  `benchmarks/live_evaluation.py` (68%) and the converted adapters (64–71%)
  miss mainly their `main()` tails, which contain real arg-validation logic
  (`benchmarks/live_evaluation.py:454-455`).
- **Fix:** run `benchmarks.smoke` under coverage or exclude it from
  `--source`, then ratchet the floor toward the measured value (84–85%)
  per the "ratchet up, never lower silently" policy in `ci.yml:73-78`;
  add arg-validation tests for the `main()` entry points if the ratchet
  needs the statements.

#### Solution (architect, 2027-01-01) — group G11

Run `benchmarks.smoke` under coverage (`--append`) so its 41 statements enter the measured denominator instead of scoring 0%, update the baseline/policy comment, and ratchet the floor 80→85 inside #39’s threshold step. Headroom is ~55 statements post-fix; `harness.main()` argv tests are explicitly deferred with a recorded follow-up. [full solution](solutions/44.md). G11 second PR after #39; combined ci.yml shape is in ORCHESTRATION.md §7 (the §3 single-step draft is overridden — timeout stays out of the always() step).

### M5 [minor][tests][confirmed] A few assertions are tautological or disjunctive (would pass under consistently-wrong behaviour)

- `tests/test_evaluation_suite.py:30-33`: `assertIsInstance(outcome.grasped, bool)`
  plus `outcome.success == outcome.grasped and outcome.released and outcome.placed`
  recomputes the expected value from the outcome's own fields — it passes
  even if the scripted episode failed every stage consistently.
  Mitigated by the surrounding concrete asserts (`terminated`, `action_count == 6`,
  trace length/last action), so this is weakness, not vacuity.
- `tests/test_benchmark_evaluation.py:43`: `assertIn(detail, failure_details + ("grasped, released, and placed within tolerance",))`
  passes on either branch; it never pins which outcome the real
  `two_object_sort` episode produced.
- **Fix:** pin concrete outcomes (`assertTrue(outcome.success)`,
  exact detail string) — the scripted policy is deterministic and both
  assertions can be made exact.

#### Solution (architect, 2027-01-01) — group G21

Replace the isinstance-bool/recomputed-success and disjunctive-detail assertions with concrete pins on the deterministic `two_object_sort` episode (all stage flags, exact detail string, exact counts) in both evaluation test files, keeping genuinely invariant checks separately. Tests-only. [full solution](solutions/45.md). Individual PR before #23 (G10b re-probes; never relax back to a disjunction) — must read solutions/23.md.

### M6 [minor][tests][confirmed] Mock fidelity gaps: intent `urlopen` mocks and the harness FakeSim diverge from real paths

- **Intent:** `tests/test_intent_harness.py:78` builds
  `HTTPError("url", 503, "busy", {}, None)` — `fp=None`, so any
  error-body handling (tracked separately as open issue #14) is untestable
  through these mocks. `Mock()` responses (`:36-42`) never set an integer
  `.status`; `roboarm/intent.py:254-255` falls back to 200 for non-int
  status, so the asserted `status_code == 200` passes via the fallback
  rather than via a faithful response object. (The shape-invalid-200
  mislabelling is open issue #13; not duplicated here.)
- **Harness fakes:** `tests/test_run_artifacts.py:57-110` — `FakeSim.execute`
  sets `held = objects[0]` on any accepted gripper-close (real sim requires
  contact; see the empty-grasp asserts in `tests/test_safety_verification.py:26-30`),
  and `FakeP.getLinkState` returns fixed coordinates, so the diagnostic-GT
  asserts at `:328-335` verify transforms of hard-coded fake geometry.
  The only real-sim coverage in this file (`:839-856`) asserts PNG shape
  only; `capture_diagnostic_ground_truth` on a real `TableSim` is untested.
  `make_choose` (`:113-153`) fabricates trace dicts with fields the real
  intent path may not emit — mitigated by the genuine real-intent
  integration test at `:518`.
- **Fix:** give mock responses an explicit `status = 200`; build one
  `HTTPError` with an `io.BytesIO` body; add one real-`TableSim`
  diagnostic-GT test asserting `not_model_visible` and workspace coords
  within tolerance of `perceive()`.

### M7 [minor][tests][confirmed] Suite writes real `artifacts/runs/*` into the working tree (non-hermetic tests)

- `cli.run(..., model=True)` tests without an explicit temp `artifact_dir`
  (`tests/test_cli_live.py:35` and siblings; `tests/test_run_artifacts.py:644-661`
  default-dir case) create `artifacts/runs/<timestamp>-<slug>-<rand6>/`
  under the process cwd. Observed after audit runs: 520K and dozens of run
  dirs in the worktree's ignored `artifacts/`. Harmless to git, but tests
  are not hermetic wrt cwd (read-only cwd, shared checkouts, unbounded
  accumulation across runs; same-second collisions rely on the 6-hex suffix).
- **Fix:** pass temp `artifact_dir` (or `disable_run_artifacts=True` where
  logging is not under test) in the affected tests.

#### Solution (architect, 2027-01-01) — group G22

Pass `disable_run_artifacts=True` at the two `cli.run(model=True)` test call sites so the suite stops writing real `artifacts/runs/*` directories into the working tree. Neither test asserts anything about logging; no production change and no cwd-clean assertion added. [full solution](solutions/47.md). Individual tests-only PR after G3; must read solutions/38.md (same test file, disjoint methods).

### M8 [minor][docs-sync][confirmed] `AGENTS.md` test instructions omit the CI-enforced gates

- `AGENTS.md:17` documents only `unittest discover` and
  `benchmarks.evaluation --repeats 5` (both verified accurate, §checks).
  CI additionally enforces `compileall`, three `--help` smokes,
  `benchmarks.smoke`, and `coverage report --fail-under=80`
  (`.github/workflows/ci.yml:48-84`); the coverage floor is mentioned
  nowhere in `AGENTS.md`. A contributor following `AGENTS.md` locally can
  pass every documented command and still fail CI by adding untested code.
- **Fix:** add the compileall/help/smoke commands and the 80% coverage
  floor (with the isolated-install note) to the Testing Guidelines.

#### Solution (architect, 2027-01-01) — group G15

Add one canonical gate block to AGENTS.md Testing Guidelines (ci.yml-canonical sentence plus the enumerated local commands in CI order, with the coverage-install/floor and smoke notes), shrinking the Build section line to a pointer so the commands exist exactly once. Docs-only; ci.yml wins on any disagreement. [full solution](solutions/48.md). Individual PR after G11 — must read solutions/44.md and 39.md: the drafted `--fail-under=80`/smoke-outside-coverage text is overridden to mirror final ci.yml (floor 85, smoke under coverage).

## RESIDUAL (documented, no separate issues per deliverable scope)

- Actions are major-pinned, not SHA-pinned (`ci.yml:21` checkout@v4,
  `:27` setup-python@v5, `:88` upload-artifact@v4); `permissions:
  contents: read` (`:9-10`) limits blast radius. Standard practice, noted.
- pip cache key covers only `requirements.txt` (`ci.yml:31`); the
  `coverage>=7,<8` install (`:39`) can drift without cache invalidation.
- `requirements.txt:1-2` pins the only two direct deps exactly (verified
  against the installed venv) but without hashes or transitive lock; both
  deps' transitive sets are effectively empty/singletons today.
- `.vscode/` is ignored wholesale (`.gitignore:31`): clean-room default,
  but shared editor settings can never be tracked without a force-add and
  an exception rule. Accepted tradeoff; flagging only.
- `.editorconfig:21` sets `trim_trailing_whitespace = false` for `*.md`
  while CI's `git diff --check` (`ci.yml:58`) flags trailing whitespace in
  any changed file, including Markdown — editor/CI disagreement nit.
#### Solution (architect, 2027-01-01) — group G16

Set `trim_trailing_whitespace = true` for `[*.md]` in `.editorconfig` (aligning editor with CI’s unconditional `git diff --check`) and delete the single stray trailing space in the APPROACH doc; `ci.yml` unchanged. No tracked Markdown relies on trailing-space hard breaks. [full solution](solutions/99.md). Same G16 config PR as #41+#102; must read solutions/41.md and 102.md. G15 (#48) documents the gate afterwards.

- `roboarm/intent.py:31` captures `OPENCODE_SESSION_ID` at import time;
  env changes after import are ignored (tests patch `_SESSION_ID` directly,
  `tests/test_simulation.py:167`). By design for process-lifetime sessions.
- `tests/test_intent_harness.py:119-123` admits whole-event JSON
  serialisability is not asserted under the patched clock (a `MagicMock`
  leaks into `latency_seconds`); records-only `json.dumps` is asserted.
  A neighbouring test (`:186`) does dump the whole event with an injected
  sleep, so the gap is narrow.
- `x.swp.backup` is not ignored (`*.swp` only) — trivial.

#### Solution (architect, 2027-01-01) — group G16

Add `*.swp.backup` and the symmetric `*.swo.backup` to `.gitignore`, each adjacent to its base pattern, so backup-suffixed swap files are ignored at root, nested, and hidden paths. Two lines, probed against a scratch copy. [full solution](solutions/102.md). Same G16 config PR as #41+#99; must read solutions/41.md and 99.md.

## Verified sound

- **Suite:** 113/113 pass clean in ~5.2 s; no skips/xfail; no test >0.79 s;
  no real sleeps (clock patched / `sleep=` injected / `StubRng` deterministic,
  `tests/test_intent_harness.py:13-20,89-99,176,199-202`); seeded
  repeatability asserted directly (`tests/test_simulation.py:125-126`,
  `tests/test_evaluation_suite.py:16-17`); standalone file runs pass.
- **Behaviour-over-trivia (mostly):** intent tests assert on the actual wire
  payload (model id, image parts, session header, secret-free trace,
  `tests/test_intent_harness.py:341-362`), retry/backoff arithmetic, and
  attempt records; harness tests assert feedback strings reaching the next
  model call (`tests/test_cli_live.py:89,118,143,255`); real-sim tests assert
  physics/perception outcomes with tolerances (`tests/test_simulation.py:80-116`).
  Constant-pinning tests (`tests/test_settings.py:18-32`, converted-golden
  tests) act as deliberate policy pins.
- **Env shield where it exists:** all 17 `IntentHarnessTests` pass under the
  polluted env (M1 is about the missing shield elsewhere, not this class).
- **CI:** YAML parses; `fetch-depth: 0` + base-SHA guard with `0{40}`/unresolvable
  fallback (`ci.yml:54-59`) is correct for PR (`base.sha`) and push
  (`event.before`) events; concurrency cancel per ref (`:12-14`) is sane;
  upload step's `if: always()` is present (PR #9 minor fixed at that step —
  see M2 for the remaining generation-step gap); cold-cache worst case
  (3m41s observed) is well inside the 30-minute timeout.
- **Hygiene:** `.env`/` .env.*` ignored everywhere incl. subdirs, `.env.example`
  committable and tracked; `artifacts/`, `benchmarks/upstream/`,
  coverage outputs, `.venv/` ignored; 65 tracked files contain no secrets,
  artifacts, or caches; history scan found no real credentials (pattern-based;
  see checks table). `CODEOWNERS` (`* @architgore050`) matches the
  sole-committer comment. PR template matches `AGENTS.md` policy
  (squash, independent review, modality labelling, no-secrets checklist).
- **Docs commands:** every command in `AGENTS.md:11-17` was executed and
  works (venv creation path `python3.12` exists, 3.12.15; CLI example
  exit 0; `--repeats 5` flag exists on `benchmarks.evaluation`).

## Not checked

- GitHub branch-protection / required-check settings (server-side, not in repo).
- Runner-side PyBullet sdist build reproducibility beyond the observed
  PR #9 cold run and subsequent green runs; macOS/Windows editor behaviour
  for `.editorconfig`.
- Systematic mutation testing — M5/M6 are by-reading assessments, not
  mutation runs.
- Flakiness under load/parallelism beyond 3 clean-environment repetitions
  and 3 standalone-file runs on this machine.
- Live model paths (no paid calls made, per review policy); fork-PR
  whitespace edge cases (no forks) beyond reading the guard logic.
- `.env` contents in the maintainer's main checkout (only the worktree,
  which has none, was scanned via git history).

## Issues filed

One issue per MINOR above (dedupe: open #13/#14/#15 are intent/run-logging
implementation findings; M6 cross-references #13/#14 without duplicating
them; M3 references the PR #9 review minor, which had no issue):

- M1 — env-leak class-wide (`test_run_artifacts`)
- M2 — CI coverage artifact generation on failure path
- M3 — `.gitignore` unanchored `build/`/`dist/` (PR #9 review minor, still open)
- M4 — coverage floor composition/headroom (`benchmarks/smoke.py` 0%, harness 82%)
- M5 — tautological/disjunctive assertions
- M6 — mock fidelity (intent `urlopen` mocks, FakeSim/FakeP)
- M7 — suite pollutes cwd with `artifacts/runs/*`
- M8 — `AGENTS.md` omits CI coverage/smoke gates

Exact issue numbers are on the orchestrator summary; this doc is the
evidence record linked from each issue.
