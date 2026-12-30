"""Closed-loop language-to-action harness for the 3D simulated workspace."""
import argparse
import time

from .intent import choose_action
from .perception import perceive
from .sim import TableSim


def run(task: str, *, gui=False, max_turns=24):
    sim = TableSim(gui=gui)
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
    args = parser.parse_args()
    if args.max_turns < 1:
        parser.error("--max-turns must be positive")
    run(args.task, gui=args.gui, max_turns=args.max_turns)


if __name__ == "__main__":
    main()
