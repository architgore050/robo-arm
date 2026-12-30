"""Bounded offline baseline evaluation over the native PyBullet task catalog."""
from __future__ import annotations

from dataclasses import dataclass

from .perception import perceive
from .scenarios import evaluate_placement, make_scenario, scenario_names
from .sim import TableSim
from .types import Action


@dataclass(frozen=True)
class TaskOutcome:
    scenario: str
    seed: int
    target_id: str
    success: bool
    grasped: bool
    distance_cm: float | None
    detail: str


def evaluate_scenario(name: str, *, seed: int = 0, variation_cm: float = 0.0, gui: bool = False) -> TaskOutcome:
    """Run one deterministic scripted pick/place episode without model inference."""
    scene = make_scenario(name, seed, variation_cm)
    sim = TableSim.from_scenario(scene, gui=gui)
    try:
        target = next(obj for obj in sim.objects if obj.object_id == scene.target_id)
        obs = perceive(sim.capture())
        estimate = next((item for item in obs.objects if item.segmentation_id == target.body_id), None)
        if estimate is None:
            return TaskOutcome(name, seed, scene.target_id, False, False, None, "target not visible to camera/perception")
        actions = (
            Action("move", estimate.x_cm, estimate.y_cm, estimate.height_cm + 10),
            Action("move", estimate.x_cm, estimate.y_cm, estimate.height_cm),
            Action("gripper", state="closed"),
            Action("move", scene.goal_xy_cm[0], scene.goal_xy_cm[1], 15),
            Action("move", scene.goal_xy_cm[0], scene.goal_xy_cm[1], 5),
            Action("gripper", state="open"),
        )
        grasped = False
        for index, action in enumerate(actions):
            result = sim.execute(action)
            if not result.accepted:
                return TaskOutcome(name, seed, scene.target_id, False, grasped, None, result.detail)
            if index == 2:
                grasped = sim.held is target
        score = evaluate_placement(sim, scene.target_id, scene.goal_xy_cm)
        return TaskOutcome(name, seed, scene.target_id, score.success, grasped, score.distance_cm,
                           "placed within tolerance" if score.success else "final position outside tolerance")
    finally:
        sim.close()


def run_catalog(*, seed: int = 0, variation_cm: float = 0.0, max_tasks: int | None = None) -> tuple[TaskOutcome, ...]:
    """Cycle a bounded prefix of the catalog and return per-task outcomes."""
    names = scenario_names()
    if max_tasks is not None:
        if max_tasks < 1:
            raise ValueError("max_tasks must be positive")
        names = names[:max_tasks]
    return tuple(evaluate_scenario(name, seed=seed, variation_cm=variation_cm) for name in names)
