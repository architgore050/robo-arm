"""Closed-loop language-to-action harness for the 3D simulated workspace."""
import argparse
import time
from collections.abc import Callable

from .intent import choose_action
from .evaluation import evaluate_scenario, run_catalog
from .perception import perceive
from .scenarios import make_scenario, scenario_names
from .sim import TableSim
from .verification import verify_placement


def run(task: str, *, gui=False, max_turns=24, scenario="two_object_sort", seed=0, variation_cm=0.0,
        model=False, model_id=None, model_supports_image=None, structured_output=True,
        session_id=None, on_request: Callable | None = None,
        on_observation: Callable | None = None, on_action_result: Callable | None = None):
    if not model:
        outcome = evaluate_scenario(scenario, seed=seed, variation_cm=variation_cm, gui=gui)
        print(f"offline scenario={outcome.scenario} seed={outcome.seed} success={outcome.success} "
              f"grasped={outcome.grasped} distance_cm={outcome.distance_cm} detail={outcome.detail}")
        return outcome
    scene = make_scenario(scenario, seed, variation_cm)
    sim = TableSim.from_scenario(scene, gui=gui)
    try:
        print("Simulation: PyBullet DIRECT" if not gui else "Simulation: PyBullet GUI")
        history = []
        for turn in range(1, max_turns + 1):
            started = time.perf_counter()
            phase = time.perf_counter()
            observation = perceive(sim.capture())
            if on_observation is not None:
                on_observation(turn, observation)
            perception_s = time.perf_counter() - phase
            objects = ", ".join(f"{o.color} id={o.segmentation_id}@({o.x_cm:.1f},{o.y_cm:.1f},{o.height_cm:.1f}cm)" for o in observation.objects)
            print(f"turn={turn} frame={observation.frame.frame_id} objects={objects or 'no objects'}")
            phase = time.perf_counter()
            action = choose_action(task, observation, history, model_id=model_id,
                                   include_image=model_supports_image, structured_output=structured_output,
                                   session_id=session_id, on_request=on_request)
            inference_s = time.perf_counter() - phase
            if action.kind == "done":
                if action.object_id is None or action.goal_xy_cm is None:
                    raise RuntimeError("completion claim did not include an object id and target")
                target = next(item for item in sim.objects if item.object_id == scene.target_id)
                expected_visible_id = f"body-{target.body_id}"
                if action.object_id != expected_visible_id:
                    raise RuntimeError(f"model completion claim named {action.object_id}; task target is {expected_visible_id}")
                if action.goal_xy_cm is None or ((action.goal_xy_cm[0] - scene.goal_xy_cm[0]) ** 2 +
                        (action.goal_xy_cm[1] - scene.goal_xy_cm[1]) ** 2) ** 0.5 > 3:
                    raise RuntimeError("model completion claim named a goal outside the task's 3 cm tolerance")
                verification = verify_placement(sim, scene.target_id, scene.goal_xy_cm)
                print(f"turn={turn} action=done verified={verification.success} detail={verification.detail} "
                      f"distance_cm={verification.distance_cm:.2f} perception_s={perception_s:.3f} "
                      f"inference_s={inference_s:.3f} total_s={time.perf_counter()-started:.3f}")
                if not verification.success:
                    raise RuntimeError(f"model completion claim rejected: {verification.detail}")
                return verification
            phase = time.perf_counter()
            result = sim.execute(action)
            if on_action_result is not None:
                on_action_result(turn, action, result)
            simulation_s = time.perf_counter() - phase
            print(f"turn={turn} action={action} accepted={result.accepted} detail={result.detail} "
                  f"perception_s={perception_s:.3f} inference_s={inference_s:.3f} "
                  f"simulation_s={simulation_s:.3f} total_s={time.perf_counter()-started:.3f}")
            if not result.accepted:
                raise RuntimeError(result.detail)
            history.append(f"turn {turn}: action={action}; result={result.detail}; visible_objects={objects or 'none'}")
            history = history[-6:]
            if gui:
                time.sleep(0.2)
        raise RuntimeError(f"model did not complete within {max_turns} observation/action turns")
    finally:
        sim.close()


def main():
    parser = argparse.ArgumentParser(description="LLM-controlled pick-and-place in a 3D Franka Panda simulation")
    parser.add_argument("task", nargs="?", default="pick up the blue cube and place it near x=42 cm, y=42 cm")
    parser.add_argument("--gui", action="store_true", help="show the PyBullet 3D workspace window")
    parser.add_argument("--max-turns", type=int, default=24)
    parser.add_argument("--scenario", choices=scenario_names(), default="two_object_sort")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--variation-cm", type=float, default=0.0)
    parser.add_argument("--model", action="store_true", help="opt in to OpenCode Go model inference")
    parser.add_argument("--evaluate-catalog", action="store_true", help="run offline scripted episodes across the scenario catalog")
    parser.add_argument("--max-tasks", type=int, default=None, help="bound catalog evaluation to the first N scenarios")
    args = parser.parse_args()
    if args.max_turns < 1:
        parser.error("--max-turns must be positive")
    if not 0 <= args.variation_cm <= 6:
        parser.error("--variation-cm must be between 0 and 6")
    if args.max_tasks is not None and args.max_tasks < 1:
        parser.error("--max-tasks must be positive")
    if args.evaluate_catalog:
        if args.model:
            parser.error("--evaluate-catalog is offline; omit --model")
        outcomes = run_catalog(seed=args.seed, variation_cm=args.variation_cm, max_tasks=args.max_tasks)
        for outcome in outcomes:
            print(f"scenario={outcome.scenario} success={outcome.success} grasped={outcome.grasped} "
                  f"distance_cm={outcome.distance_cm} detail={outcome.detail}")
        passed = sum(outcome.success for outcome in outcomes)
        print(f"summary: {passed}/{len(outcomes)} successful")
    else:
        run(args.task, gui=args.gui, max_turns=args.max_turns, scenario=args.scenario,
            seed=args.seed, variation_cm=args.variation_cm, model=args.model)


if __name__ == "__main__":
    main()
