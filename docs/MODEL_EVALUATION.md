# RoboArm model evaluation

## What the fast evaluation does

`python -m benchmarks.evaluation` runs the scripted six-action baseline. It
does not call an LLM. Its short runtime is expected; those results measure the
camera/perception/simulation path and the scripted controller, not model
reasoning, multimodal perception, or inference latency. Its JSON output is
useful for baseline diagnostics only.

## Live model protocol

Live comparisons use the same scenario, seed, task, variation, action budget,
and simulator success oracle for each model. Each episode resets to the same
seeded scene. The oracle uses the scenario's fixed target object and goal
coordinate, then checks actual Bullet position, release, table support, and
stationarity. A model's `done` response or claimed goal cannot set the oracle.

The first pass should be a small paired pilot (one or two seeds across a
simple scene and a clutter/occlusion scene), with at most 12 model calls per
episode. Expand the fixed seed bank only after the request path, reset, artifacts,
and scorer have been checked. A call limit is reported as truncation/failure;
transport retries are recorded separately and do not increase the policy's
action budget.

Current model input modes are not identical. The live runner fetches the public
Go model catalog and selects active chat models with $0 input and output price.
On 2026-12-31, the catalog listed `beam-contributor` and
`iceman-contributor-free`. Beam returned valid JSON in a minimal probe; Iceman
passed an exact `choose_action` parser call (its initial 32-token probe was
truncated). Both are text-only, so they receive the task and structured
RGB-D/segmentation-derived object summary. `muse-ember-1.1` accepts images and
gets that summary plus the RGB frame, but it is not part of the free-model set.
Label results by input modality and keep image-enabled and sensor-only
comparisons separate.

Do not use `beam-contributor-free`: it was not in the catalog and returned
HTTP 400 (“model is not included in OpenCode Go”). Older `beam-free` references
are not a current catalog entry; use a model ID returned by live discovery.

The public model catalog is metadata, not proof that a particular account can
use a model. The runner discovers public metadata without credentials and
records inference failures. A successful probe establishes that the tested
credential could obtain an action response at that time, not that the model
will complete a task. Check the catalog and account access before a large
campaign. The catalog endpoint is
[`GET /inference/go/v1/models`](https://opencode.ai/inference/go/v1/models); its
metadata includes model IDs, modality, cost, and Go availability.

### Measures to report

- Primary: terminal task success rate with episode count and task-wise rates.
- Stage progress: target object grasped, released, at the scenario goal, and
  stable on the table.
- Failures: invalid response, unreachable motion, empty grasp, wrong target,
  wrong goal, timeout/action budget, provider error, and other termination.
- Inference: calls per episode, retries, HTTP status, provider usage when
  supplied, per-request latency, episode wall time, and latency percentiles.
- Secondary task-quality measure: fraction of action budget used and final
  object-to-goal distance. Never rank by speed alone.
- Uncertainty: report per-task counts and confidence intervals when the seed
  bank is large enough. Use paired seed/task comparisons between models.

Do not combine text-only and image-enabled runs into one unqualified model
ranking. Keep environment, prompt, model ID, input mode, action limit, timeout,
retry policy, seeds, and simulator version fixed and recorded.

Run the small paired pilot with the live harness:

```sh
python -m benchmarks.live_evaluation --include-muse \
  --scenario two_object_sort --scenario dense_cluster \
  --repeats 2 --seed-start 20 --variation-cm 2 --max-turns 12 \
  --artifact-root artifacts/live-evaluation
```

The runner prints a preflight upper bound on model calls, then task-wise Wilson
95% intervals and mean episode wall time. A two-seed interval is intentionally
wide and is only a pilot; it cannot establish a close winner.

### Saved episode artifacts

Each live run should have a timestamped directory and one manifest plus one
episode record per model/task/seed. Store:

- run configuration, UTC start, Git commit, Python/dependency versions,
  endpoint hostname, model ID, task, seed, scenario, variation, prompt version,
  call/action budget, and input modality;
- each RGB frame as PNG and matching metric depth and segmentation arrays;
- sensor summary and exact system/user text sent, excluding credentials,
  authorization/session headers, and image base64 (the PNG is stored separately);
- raw model text, parsed action, request status, attempts, latency, and provider
  usage if returned;
- simulator action result and IK error, plus final independent oracle checks;
- error/termination reason and episode wall time.

Input/output artifacts can contain prompts and provider responses. Keep them
local and do not commit them. These trials use synthetic scenes and should not
include personal data.

## Initial results

| Run | Models | Episodes | Result | Notes |
| --- | --- | ---: | --- | --- |
| Native scripted baseline, seed 4, variation 2 cm | No model | 7 | 5/7 successful | `tall_and_short` and `edge_to_edge` expose IK reach misses. This is not model evidence. |
| OpenCode Go availability probe, 2026-12-31 | `beam-contributor`, `iceman-contributor-free` | 0 episodes | Both parsed actions | This verifies request/parse availability only; it does not verify task success. `beam-contributor-free` and legacy `beam-free` returned HTTP 400. |
| Converted agentic smoke probes | `beam-contributor` | 3 | 0/3 verified | LIBERO-shaped, CALVIN-shaped, and SIMPLER-shaped RoboArm probes each produced several valid actions before an inference timeout. These are translated tasks, not official benchmark scores. See [converted probe details](../benchmarks/converted/README.md). |
| Image-only OpenCode matrix | `muse-ember-1.1` | 2 | 0/2 verified | One seed each on `two_object_sort` and `dense_cluster`; both episodes ended on inference timeouts. See [evaluation results](EVALUATION_RESULTS.md). |

Do not name a “best model” until all candidates have been run on the same
paired episodes with artifacts and the same oracle. Separate sensor-summary
and raw-image results; report uncertainty and model-call/latency differences.

## Benchmark lessons and sources

- [LIBERO](https://arxiv.org/abs/2306.03310) uses task-specific success checks
  and repeated initial states. RoboArm adopts paired seeded trials and explicit
  success denominators, but does not claim LIBERO compatibility.
- [CALVIN](https://arxiv.org/abs/2112.03227) measures language-conditioned
  multi-task chains and reports chain-length success with a task oracle. RoboArm
  has no chain oracle yet; each scenario starts a new episode.
- [ManiSkill evaluation guidance](https://maniskill.readthedocs.io/en/latest/user_guide/learning_from_demos/setup.html)
  separates task success, episode termination, and rollout statistics. RoboArm
  similarly keeps stage results and termination cause separate.
- [OpenCode Go model catalog](https://opencode.ai/inference/go/v1/models) is the
  runtime source for model ID, modality, cost, and plan metadata.
- [OpenCode Go model and data-use information](https://opencode.ai/docs/console/go)
  lists Beam Contributor as free and documents the Contributor model training
  terms and Go allowance behavior.
