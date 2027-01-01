"""Reusable model-in-the-loop RoboArm episode harness.

The CLI and benchmark adapters call :func:`run_episode`; only this module
coordinates perception, model requests, simulation actions, and verification.
"""
from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from .intent import PROMPT_VERSION, choose_actions
from .perception import perceive
from .run_artifacts import capture_diagnostic_ground_truth, create_run_recorder, default_run_dir
from .scenarios import make_scenario, scenario_names
from .settings import (
    MODEL,
    MODEL_INPUT_MODALITIES,
    MODEL_STRUCTURED_OUTPUT,
    REQUIRE_IMAGE_INPUT,
    supports_image,
)
from .sim import TableSim
from .types import ActionResult
from .verification import verify_placement


def run_episode(
    task: str,
    *,
    gui: bool = False,
    max_turns: int = 24,
    scenario: str = "two_object_sort",
    seed: int = 0,
    variation_cm: float = 0.0,
    model_id: str | None = None,
    model_supports_image: bool | None = None,
    model_modalities=None,
    structured_output: bool | None = None,
    session_id: str | None = None,
    on_request: Callable | None = None,
    on_observation: Callable | None = None,
    on_action_result: Callable | None = None,
    artifact_dir: str | Path | None = None,
    run_recorder=None,
):
    """Run one LLM-controlled episode and return the independent placement result.

    Model IDs can be overridden for a paired evaluation, while the default ID,
    modality policy, and provider settings come from ``roboarm.settings``.
    Catalog-driven callers pass that candidate's modality metadata explicitly.

    ``artifact_dir`` optionally enables per-run artifact logging (manifest,
    ``events.jsonl`` timeline, per-turn images, diagnostic ground truth --
    see ``roboarm.run_artifacts``); ``run_recorder`` may supply a prepared
    recorder instead. Logging never alters the model-visible prompt or
    history, and a logging failure warns once and disables the recorder
    rather than failing the episode.
    """
    selected_model = model_id or MODEL
    image_enabled = (
        model_supports_image
        if model_supports_image is not None
        else supports_image(selected_model, model_modalities)
    )
    if REQUIRE_IMAGE_INPUT and not image_enabled:
        raise ValueError(f"model {selected_model!r} is text-only; RGB image input is required")
    selected_structured_output = structured_output
    if selected_structured_output is None:
        selected_structured_output = MODEL_STRUCTURED_OUTPUT if selected_model == MODEL else True
    if max_turns < 1:
        raise ValueError("max_turns must be positive")
    if not 0 <= variation_cm <= 6:
        raise ValueError("variation_cm must be between 0 and 6")

    episode_started = time.perf_counter()
    scene = make_scenario(scenario, seed, variation_cm)

    recorder = run_recorder
    if recorder is None and artifact_dir is not None:
        try:
            recorder = create_run_recorder(
                Path(artifact_dir),
                task=task,
                model_id=selected_model,
                modalities=model_modalities,
                image_enabled=image_enabled,
                structured_output=selected_structured_output,
                scenario=scenario,
                seed=seed,
                variation_cm=variation_cm,
                max_turns=max_turns,
                gui=gui,
                prompt_version=PROMPT_VERSION,
                target_id=scene.target_id,
                goal_xy_cm=scene.goal_xy_cm,
            )
        except Exception as exc:
            print(f"warning: run artifact logging disabled for {artifact_dir}: {exc}")
            recorder = None
    recorder_directory = getattr(recorder, "directory", None) if recorder is not None else None
    if recorder_directory is not None:
        print(f"run_artifacts={recorder_directory}")

    recorder_failed = False

    def _log_call(method: str, *args, **kwargs):
        nonlocal recorder, recorder_failed
        if recorder is None or recorder_failed:
            return None
        try:
            return getattr(recorder, method)(*args, **kwargs)
        except Exception as exc:
            recorder_failed = True
            print(f"warning: run artifact logging failed: {exc}")
            return None

    def _timings(perception_s: float, inference_s: float, simulation_s: float) -> dict:
        return {
            "perception_s": round(perception_s, 6),
            "inference_s": round(inference_s, 6),
            "simulation_s": round(simulation_s, 6),
        }

    sim = None
    perception_total_s = 0.0
    inference_total_s = 0.0
    simulation_total_s = 0.0
    try:
        sim = TableSim.from_scenario(scene, gui=gui)
        print("Simulation: PyBullet DIRECT" if not gui else "Simulation: PyBullet GUI")
        history: list[str] = []
        last_recovery_feedback: str | None = None
        force_single_next = False
        recorded_model_turns: set[int] = set()

        def _recorder_on_request(turn: int):
            def _callback(trace) -> None:
                recorded_model_turns.add(turn)
                _log_call("record_model_event", turn, trace)
                if on_request is not None:
                    on_request(trace)
            return _callback

        def _synthesized_model_event(turn: int, observation, actions=(), error=None) -> None:
            _log_call(
                "record_model_event", turn,
                {
                    "model": selected_model,
                    "frame_id": getattr(getattr(observation, "frame", None), "frame_id", None),
                    "prompt_version": PROMPT_VERSION,
                    "input_mode": "rgb_plus_sensor_summary" if image_enabled else "sensor_summary_only",
                    "view_count": 0,
                    "structured_output": selected_structured_output,
                    "attempts": 0,
                    "attempt_errors": [],
                    "retry_count": 0,
                    "latency_seconds": None,
                    "raw_response": None,
                    "parsed_actions": [asdict(a) for a in actions],
                    "status_code": None,
                    "usage": None,
                    "error": error,
                    "synthesized_by_harness": True,
                },
            )

        def reject_turn(turn: int, action, reason: str) -> None:
            """Record rejected decisions and give the agent feedback next turn."""
            nonlocal history, last_recovery_feedback
            last_recovery_feedback = reason
            feedback = (
                f"turn {turn}: action={action}; rejected={reason}; "
                f"visible_objects={objects or 'none'}"
            )
            if on_action_result is not None:
                on_action_result(turn, action, ActionResult(False, reason))
            history.append(feedback)
            history = history[-6:]
            print(f"turn={turn} decision_rejected={reason}; asking model to replan")
            _log_call(
                "record_rejection", turn, action, reason,
                feedback=feedback,
                diagnostic=capture_diagnostic_ground_truth(sim, action),
            )

        for turn in range(1, max_turns + 1):
            started = time.perf_counter()
            phase = time.perf_counter()
            observation = perceive(sim.capture())
            _log_call(
                "record_observation", turn, observation,
                diagnostic=capture_diagnostic_ground_truth(sim),
            )
            if on_observation is not None:
                on_observation(turn, observation)
            perception_s = time.perf_counter() - phase
            perception_total_s += perception_s
            objects = ", ".join(
                f"{obj.color} id={obj.segmentation_id}@({obj.x_cm:.1f},{obj.y_cm:.1f},{obj.height_cm:.1f}cm)"
                for obj in observation.objects
            )
            print(f"turn={turn} frame={observation.frame.frame_id} objects={objects or 'no objects'}")
            phase = time.perf_counter()
            try:
                actions = choose_actions(
                    task,
                    observation,
                    history,
                    model_id=selected_model,
                    include_image=image_enabled,
                    structured_output=selected_structured_output,
                    session_id=session_id,
                    on_request=_recorder_on_request(turn),
                    force_single=force_single_next,
                )
            except RuntimeError as exc:
                message = str(exc)
                if turn not in recorded_model_turns:
                    _synthesized_model_event(turn, observation, error=message)
                if not message.startswith("model returned an invalid action:"):
                    raise
                reject_turn(turn, None, message)
                force_single_next = True
                continue
            if turn not in recorded_model_turns:
                _synthesized_model_event(turn, observation, actions=actions)
            inference_s = time.perf_counter() - phase
            inference_total_s += inference_s
            force_single_next = False
            print(f"turn={turn} planned_actions={len(actions)}")
            replan = False
            for index, action in enumerate(actions, start=1):
                if action.kind == "done":
                    if action.object_id is None or action.goal_xy_cm is None:
                        reject_turn(turn, action, "completion claim did not include an object id and target")
                        force_single_next = True
                        replan = True
                        break
                    target = next(item for item in sim.objects if item.object_id == scene.target_id)
                    expected_visible_id = f"body-{target.body_id}"
                    if action.object_id != expected_visible_id:
                        reject_turn(
                            turn, action,
                            f"completion claim named {action.object_id}; task target is {expected_visible_id}",
                        )
                        force_single_next = True
                        replan = True
                        break
                    distance = ((action.goal_xy_cm[0] - scene.goal_xy_cm[0]) ** 2 +
                                (action.goal_xy_cm[1] - scene.goal_xy_cm[1]) ** 2) ** 0.5
                    if distance > 3:
                        reject_turn(
                            turn, action,
                            "completion claim named a goal outside the task's 3 cm tolerance",
                        )
                        force_single_next = True
                        replan = True
                        break
                    verification = verify_placement(sim, scene.target_id, scene.goal_xy_cm)
                    _log_call(
                        "record_verification", turn, action, verification,
                        diagnostic=capture_diagnostic_ground_truth(sim, action),
                    )
                    print(
                        f"turn={turn} action={action} verified={verification.success} detail={verification.detail} "
                        f"distance_cm={verification.distance_cm:.2f} perception_s={perception_s:.3f} "
                        f"inference_s={inference_s:.3f} total_s={time.perf_counter()-started:.3f}"
                    )
                    if not verification.success:
                        reject_turn(turn, action, f"completion claim rejected: {verification.detail}")
                        force_single_next = True
                        replan = True
                        break
                    _log_call(
                        "finish", success=True, outcome_kind="verified_success",
                        verification=verification,
                        wall_seconds=time.perf_counter() - episode_started,
                        timings=_timings(perception_total_s, inference_total_s, simulation_total_s),
                    )
                    return verification

                phase = time.perf_counter()
                result = sim.execute(action)
                simulation_s = time.perf_counter() - phase
                simulation_total_s += simulation_s
                _log_call(
                    "record_action_result", turn, action, result,
                    batch_index=index, batch_size=len(actions),
                    diagnostic=capture_diagnostic_ground_truth(sim, action),
                    simulation_s=simulation_s,
                )
                print(
                    f"turn={turn} batch_action={index}/{len(actions)} action={action} accepted={result.accepted} "
                    f"detail={result.detail} perception_s={perception_s:.3f} inference_s={inference_s:.3f} "
                    f"simulation_s={simulation_s:.3f} total_s={time.perf_counter()-started:.3f}"
                )
                if not result.accepted:
                    reject_turn(turn, action, result.detail)
                    force_single_next = True
                    replan = True
                    break
                if on_action_result is not None:
                    on_action_result(turn, action, result)
                history.append(
                    f"turn {turn} batch_action {index}/{len(actions)}: action={action}; "
                    f"result={result.detail}; visible_objects={objects or 'none'}"
                )
                history = history[-6:]
                if gui:
                    time.sleep(0.2)
            if replan:
                continue
        reason = f"model did not complete within {max_turns} observation/action turns"
        if last_recovery_feedback:
            reason += f"; last rejected decision: {last_recovery_feedback}"
        raise RuntimeError(reason)
    except BaseException as exc:
        outcome_kind = (
            "max_turns_exhausted"
            if isinstance(exc, RuntimeError) and str(exc).startswith("model did not complete within")
            else "terminal_error"
        )
        _log_call(
            "finish", success=False, outcome_kind=outcome_kind, error=exc,
            wall_seconds=time.perf_counter() - episode_started,
            timings=_timings(perception_total_s, inference_total_s, simulation_total_s),
        )
        raise
    finally:
        if sim is not None:
            sim.close()
        if recorder is not None:
            try:
                recorder.close()
            except Exception as exc:
                print(f"warning: run artifact close failed: {exc}")
        if recorder_directory is not None:
            print(f"run_artifacts={recorder_directory}")


def main() -> None:
    """Run a model episode directly from the modular harness."""
    parser = argparse.ArgumentParser(description="Run an image-conditioned RoboArm model episode")
    parser.add_argument("task", nargs="?", default="pick up the blue cube and place it near x=54 cm, y=8 cm")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--max-turns", type=int, default=24)
    parser.add_argument("--scenario", choices=scenario_names(), default="two_object_sort")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--variation-cm", type=float, default=0.0)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--artifact-dir", "--run-artifact-dir", dest="artifact_dir", type=Path, default=None,
                        help="directory for per-run artifacts (default: artifacts/runs/<timestamp>-<task-slug>/)")
    parser.add_argument("--no-run-logging", "--disable-run-logging", "--no-artifacts",
                        dest="disable_run_artifacts", action="store_true",
                        help="disable automatic per-run artifact logging")
    args = parser.parse_args()
    if args.max_turns < 1 or not 0 <= args.variation_cm <= 6:
        parser.error("max-turns must be positive and variation-cm must be between 0 and 6")
    scene = make_scenario(args.scenario, args.seed, args.variation_cm)
    target = next(obj for obj in scene.objects if obj[0] == scene.target_id)
    print(f"model={args.model} modalities={sorted(MODEL_INPUT_MODALITIES)} target={target[0]}")
    artifact_dir = None
    if not args.disable_run_artifacts:
        artifact_dir = args.artifact_dir if args.artifact_dir is not None else default_run_dir(args.task)
    result = run_episode(
        args.task,
        gui=args.gui,
        max_turns=args.max_turns,
        scenario=args.scenario,
        seed=args.seed,
        variation_cm=args.variation_cm,
        model_id=args.model,
        artifact_dir=artifact_dir,
    )
    print(f"success={result.success} detail={result.detail}")


if __name__ == "__main__":
    main()
