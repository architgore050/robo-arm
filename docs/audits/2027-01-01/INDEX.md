# RoboArm repo-wide audit — 2027-01-01

Base: `master` @ `84d835d` (PR #7 merged). Method: five parallel
independent reviewers (one per area) following
`.opencode/skills/code-review`, each with executed checks (test suite,
probes in `/tmp`, greps, artifact inspection). Each BLOCKING/MINOR
finding was filed as its own GitHub issue on `architgore050/robo-arm`
(dedup-searched first); RESIDUAL items are grouped where noted. This
index collates the five area reports; the detail lives in them.

Triage (per AGENTS.md review doctrine): the reviewer proposes, a
human disposes. For each issue below, a human decides whether it
enters the repo to-do list (`docs/TODO.md`, created on first triage)
as accepted work, or is marked won't-do with a one-line rationale on
the issue. Nothing in this audit is auto-scheduled.

## Areas

| # | Area | Report | B | M | R | Issues |
|---|------|--------|---|---|---|--------|
| 01 | Simulation, camera, perception | [01-sim-perception.md](01-sim-perception.md) | 2 | 10 | 2 | #16–#29 |
| 02 | Agent loop, intent, settings, CLI, run logging | [02-agent-loop-logging.md](02-agent-loop-logging.md) | 1 | 10 | 7 groups (doc-only) | #30–#36, #38, #40, #42, #43 |
| 03 | Benchmarks and evaluation | [03-benchmarks-evaluation.md](03-benchmarks-evaluation.md) | 1 | 7 | 1 | #49–#57 |
| 04 | Tests, CI, repo hygiene | [04-tests-ci-hygiene.md](04-tests-ci-hygiene.md) | 0 | 8 | doc-only | #37, #39, #41, #44–#48 |
| 05 | Documentation accuracy, security | [05-docs-security.md](05-docs-security.md) | 0 | 8 findings (6 issues + 2 deduped) | 1 grouped | #58–#64 |

Pre-existing open issues from PR #7's review, re-verified by area 02
and not re-filed: #13 (shape-invalid 200 recorded `ok`), #14 (HTTP
error bodies not captured), #15 (grouped residuals).

Totals: **49 issues filed by this swarm (#16–#64) = 4 BLOCKING +
41 minor-titled + 4 RESIDUAL issues (#28, #29, #57, #64), plus
doc-only residual groups in areas 02 and 04. Distinct minor
findings are 40, not 41: area 02's #43 duplicates area 01's #25
(same harness diagnostic "fingertips" finding; a human closes one
as duplicate during triage).** Full suite at audit
base: 113 tests OK (every area ran it); coverage re-measured by
area 04 at 84% total vs the CI floor of 80%.

## BLOCKING findings (4)

1. #16 — `sim.py:183`: second gripper-close orphans the first grasp
   constraint; opening clears `held` while the object stays attached,
   so the verifier can false-report "released".
2. #17 — `sim.py:170`: grasp acceptance accepts any robot-link
   contact and picks the first touching object.
3. #30 — `harness.py:524`: done-claims are verified against the
   undisclosed internal goal (54, 8) ±3 cm. Centre-worded tasks are
   therefore unscorable however well executed, and rejection feedback
   never discloses the goal. (README goal wording contradicts code.)
4. #49 — `live_evaluation.py:67-83`: termination classification
   mislabels exhausted HTTP/DNS/connection errors (and budget
   exhaustion) as `inference_timeout`, because the intent budget
   string contains "timeout" and is checked first.

## Cross-area themes

- **Goal/task contract opacity** (#30, plus area 02 prompt findings):
  the model is scored against a goal it is never told, and has no
  prompt rule linking commanded `z_cm` to fingertip reach vs the
  perceived `height_cm` (area 01 #20; live evidence in the diagnostic
  report below).
- **Close-approach perception collapse** (#18): primary-view object
  pixels go 208→3 as the arm covers the target; estimates bias to the
  visible sliver and height corrupts, while the wrist view (which
  sees thousands of target pixels) feeds no structured perception.
- **Diagnostic truthfulness** (#25, #13, #14): the logger's
  "fingertips" are finger-joint origins ~5.8 cm above the true tips;
  shape-invalid 200 responses record attempt `ok`; HTTP error bodies
  are not captured. Diagnosis tooling needs the same audit as the
  system it diagnoses.
- **Benchmark honesty** (#49, #50–#52): termination mislabelling, an
  RGB gate that trusts caller-supplied modality labels in converted
  CLIs, and catalog-failure handling that aborts even gated runs.
- **Doc drift after PRs #1–#10** (#59–#63, #26): harness assessment,
  benchmark review, README and MODEL_EVALUATION statements that
  predate retries/timeouts/batching/run-logging/CI.
- **Test/CI composition** (#37, #39, #41, #44–#48): polluted-env leakage in the
  new manifest-policy tests (the same class PR #8 fixed in intent
  tests), coverage denominator includes a 0% smoke module, harness
  is the thinnest critical module at 82%.

## Related live diagnosis (same day)

`artifacts/diagnosis-2027-01-01/REPORT.md` (gitignored local
artifact, not in this PR): three live model runs (owner's exact
prompt, corrected prompt, canonical task). Both gripper closes that
were attempted succeeded (z=5 and z=6 on the 5 cm cube); the ranked
depth causes were (1) the missing prompt depth rule, (2) close-approach
perception collapse, and (3) stochastic long-reasoning latency /
timeout-regeneration (H6). The #30 goal mismatch is a separate added
hypothesis (H7) dominating Run 1's scoring label, not ranked cause 3.
Its logger-gap findings map to #13/#14/#15/#25.

## Solutions + orchestration

Every accepted issue (53: #15–#102 per `docs/TODO.md`) has an
architect solution in [`solutions/`](solutions/) (`<NN>.md`, one per
issue), clash-resolved and grouped for implementation in
[`ORCHESTRATION.md`](ORCHESTRATION.md): **25 fix groups → 34 PRs**
(one fix subagent per group; sequential PRs within a group stay with
the same writer). Each area report above carries a compact
`#### Solution (architect, 2027-01-01) — group Gx` pointer below
every finding that has a solution, linking the full solution file
and naming its group and any must-read sibling solution.
`ORCHESTRATION.md` holds the group table, the combined contracts
for the shared-surface clusters (`sim.execute`, prompt versions,
done-claim feedback strings, benchmarks `main()`/loop, `ci.yml`),
the landing-order waves and critical path, the warnings register,
and the issues explicitly not merged. Implementers read their
group's solution **and** its orchestration amendment first.

## How to use this audit

1. Read the BLOCKING four first, then themes above.
2. Per issue, decide accept (→ add linked entry to `docs/TODO.md`
   when created) or won't-do (comment the rationale on the issue).
3. Area reports carry the evidence (file:line, probe numbers,
   checks run, verified-sound and not-checked sections) — start
   there before acting on any single finding.
