"""Closed-loop language-to-action harness for the 3D simulated workspace."""
import argparse
import time

from .intent import choose_action
from .evaluation import evaluate_scenario, run_catalog
from .perception import perceive
from .scenarios import make_scenario, scenario_names
from .sim import TableSim


def run(task: str, *, gui=False, max_turns=24, scenario="two_object_sort", seed=0, variation_cm=0.0, model=False):
    if not model:
        outcome = evaluate_scenario(scenario, seed=seed, variation_cm=variation_cm, gui=gui)
        print(f"offline scenario={outcome.scenario} seed={outcome.seed} success={outcome.success} "
              f"grasped={outcome.grasped} distance_cm={outcome.distance_cm} detail={outcome.detail}")
        return outcome
    scene = make_scenario(scenario, seed, variation_cm)
    sim = TableSim.from_scenario(scene, gui=gui)
    try:
        print("Simulation: PyBullet DIRECT" if not gui else "Simulation: PyBullet GUI")
        for _ in range(max_turns):
            observation = perceive(sim.capture())
            objects = ", ".join(f"{o.color} id={o.segmentation_id}@({o.x_cm:.1f},{o.y_cm:.1f},{o.height_cm:.1f}cm)" for o in observation.objects)
            print(f"camera frame {observation.frame.frame_id}: {objects or 'no objects'}")
            action = choose_action(task, observation)
            if action is None:
                print("Task reported complete from the latest rendered observation.")
                return
            result = sim.execute(action)
            print(f"{action} -> {result.detail}")
            if not result.accepted:
                raise RuntimeError(result.detail)
            if gui:
                time.sleep(0.2)
        raise RuntimeError(f"model did not complete within {max_turns} observation/action turns")
    finally:
        sim.close()


def main():
    parser = argparse.ArgumentParser(description="Image-conditioned pick-and-place in a 3D Franka Panda simulation")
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
