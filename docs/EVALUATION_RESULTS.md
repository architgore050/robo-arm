# RoboArm Evaluation Results

## OpenCode Go Image-Only Matrix

Checked the public OpenCode Go catalog on 2026-12-31. Its active free chat
models were `beam-contributor` and `iceman-contributor-free`; both are
text-only and therefore excluded from VLA capability evaluation. The
`beam-contributor-free` and legacy `beam-free` IDs were not available (HTTP
400). No active free image-capable chat model was listed.

Per the image-input requirement in `AGENTS.md`, the matrix used image-capable
`muse-ember-1.1` with RGB plus the RoboArm sensor summary. Muse is not free and
may use paid OpenCode Go allowance. Matrix: two native RoboArm scenes, seed 0,
2 cm position variation, 12-turn limit, one episode per scene.

| Model / mode | Scene | Episodes | Verified success | Actions accepted | Model requests | HTTP attempts | Episode time | Failure |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Muse Ember 1.1 / RGB + sensor summary | `two_object_sort` | 1 | 0/1 | 1 | 2 | 3 | 44.66 s | Request 2 timed out on both attempts |
| Muse Ember 1.1 / RGB + sensor summary | `dense_cluster` | 1 | 0/1 | 2 | 3 | 4 | 52.12 s | Request 3 timed out on both attempts |
| **Total** | **2 scenes** | **2** | **0/2** | **3** | **5** | **7** | **48.39 s mean** | **Both episodes ended on request timeout** |

The three successful requests returned valid bounded actions. Neither episode
reached a verifier-approved placement. With one trial per scene, these numbers
are a pipeline pilot, not a stable estimate of model capability. Artifacts and
full traces are under
`artifacts/opencode-image-model-matrix/20261231T032014Z-8c37fd17/` (ignored by
Git).

### Recommendation

**Proceed with Muse Ember 1.1 as the eligible image-capable OpenCode candidate, but do not call it a performance winner yet.** It is the only image-capable option found in the current OpenCode Go setup; the two free models fail the image-input eligibility rule. Muse scored 0/2 and both runs hit long request timeouts, so first stabilize inference and then run a paired multi-seed evaluation before making a capability claim.

## Comparison With Published Frontier VLA Results

These are reference points from canonical LIBERO, not head-to-head RoboArm
measurements. The RoboArm rows above use two translated tabletop scenes, a
single image-plus-summary observation path, a per-turn JSON action API, and
RoboArm's Bullet placement oracle. Published VLA results use LIBERO's own
environments, task suites, policy action interfaces, task oracles, training
data, and rollout protocols. Do not compare these percentages as though they
were obtained on the same test.

| Model | Published LIBERO success | Benchmark/protocol scope | Source |
| --- | ---: | --- | --- |
| **RoboArm + Muse Ember 1.1** | **0/2 (0%)** | Two RoboArm translated scenes, one seed each; image-enabled; timed out before verified success | This report; not a LIBERO score |
| OpenVLA-OFT | 97.1% average | Four standard LIBERO suites; fine-tuned policy | [OpenVLA-OFT project results](https://openvla-oft.github.io/), [paper](https://arxiv.org/abs/2502.19645) |
| π0.5 (fine-tuned) | 96.85% average | LIBERO Spatial 98.8%, Object 98.2%, Goal 98.0%, Long 92.4% | [Physical Intelligence OpenPI LIBERO results](https://github.com/Physical-Intelligence/openpi/blob/main/examples/libero/README.md) |
| X-VLA (LIBERO checkpoint) | 98.1% reported | Franka policy fine-tuned on LIBERO; the repository points to its evaluation protocol | [Official X-VLA repository](https://github.com/2toinf/X-VLA) |

The reference results show what published, benchmark-native VLA scores look
like; they do not establish that Muse is weaker by 96–98 points. RoboArm is
currently measuring a hosted model acting through a different harness and a
different, much smaller task set. A valid comparison needs a model adapter
that runs candidate policies in the same canonical benchmark and its official
oracle.
