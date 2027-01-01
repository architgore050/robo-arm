# Repository Guidelines

## Project Structure

`roboarm/` contains the Python package: simulation, virtual camera, perception, intent/model handling, verification, scenarios, settings, and CLI. `tests/` contains `unittest` coverage for those modules and evaluation flows. `benchmarks/` holds native evaluation runners and lightweight adapters; benchmark-specific upstream checkouts are local references and are git-ignored. `docs/` contains model evaluation notes. Runtime outputs belong in `artifacts/` (also ignored).

## Build, Test, and Development

Use Python 3.12 and install dependencies into a virtual environment:

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m roboarm.cli --scenario four_object_clutter --seed 4 --variation-cm 2
```

Run the suite with `.venv/bin/python -m unittest discover -s tests -v`. Run repeated deterministic evaluation with `.venv/bin/python -m benchmarks.evaluation --repeats 5`. Model inference is opt-in through the CLI's `--model` flag; configure credentials in a local `.env` based on `.env.example`, and do not commit secrets.

## Coding Style and Naming

Follow standard Python style: four spaces per indent, descriptive `snake_case` functions and variables, `PascalCase` classes, and uppercase constants. Keep simulation, camera, perception, and evaluation responsibilities in their existing modules. There is no configured formatter or linter, so keep changes consistent with nearby code and use type hints where existing interfaces do.

## Testing Guidelines

Tests use Python's built-in `unittest` framework and are named `test_*.py`; test classes end in `Tests`. Add focused tests for behavior changes, especially simulator bounds, sensor output, verification, seeded repeatability, and mocked model requests. The full suite runs headlessly with PyBullet DIRECT; it does not require live model credentials.

## Commits and Pull Requests

Recent commits use short, imperative summaries (for example, “Harden action loop and expand evaluation”). Keep commits focused and describe the user-visible or evaluation change. In pull requests, include the purpose, key behavior changes, and the test command/results. For CLI or report changes, include a representative command or output when useful; link related issues if available.

Every change lands through a pull request; do not push directly to `master`. Each PR gets at least one round of independent review by a reviewer who did not write the change (a different subagent/agent). The author addresses the findings and re-review repeats until the review is clean — only minor nits or documented residuals remain — and only then is the PR merged (squash). Keep local and upstream synced throughout: fetch/pull before starting work and after every merge, and push branches and PR updates promptly.

The reviewer posts the full detailed review as a comment on the PR itself and files each BLOCKING/MINOR finding as its own GitHub issue (searching for duplicates first) for human TODO triage per `.opencode/skills/code-review` — the reviewer proposes, a human disposes in `docs/TODO.md` (accepted entries linked from the issue; rejected items marked won't-do with a one-line rationale). The reviewer returns only a concise summary (verdict, finding counts, links to the PR comment and filed issues) to the orchestrator, never the full finding list.

## Configuration and Scope

RoboArm is a software-only PyBullet simulation; changes should not imply real-robot control or sensor-grade camera behavior. Keep `.env`, generated artifacts, and local upstream checkouts out of commits.

## Model Evaluation Eligibility

VLA evaluation matrices must include RGB image input. Exclude text-only OpenCode models from capability rankings, even if they can parse RoboArm's structured sensor summary. Label input modality in every report. Muse Ember 1.1 is image-capable and may consume paid OpenCode Go allowance; check the current catalog and report the model ID and modality before running a campaign.

## Shared Agentic Harness

`roboarm/harness.py` owns model and simulator episode I/O. The CLI and benchmark adapters should call `roboarm.harness.run_episode`; keep model defaults in `roboarm/settings.py` rather than duplicating model IDs in benchmark code.
