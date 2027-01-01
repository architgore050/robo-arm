"""Deterministic native task scenes for repeatable manipulation evaluation."""
from __future__ import annotations

from dataclasses import dataclass
import random

from .constants import WORKSPACE_ORIGIN_M


@dataclass(frozen=True)
class Scenario:
    """A named tabletop scene expressed in TableSim's object-list format."""

    name: str
    objects: tuple[tuple[str, str, float, float, float], ...]
    target_id: str
    goal_xy_cm: tuple[float, float]


_BASE = {
    "two_object_sort": (
        ("blue-cube", "blue", 28, 18, 5), ("red-cube", "red", 46, 43, 7),
    ),
    "four_object_clutter": (
        ("blue-cube", "blue", 20, 17, 5), ("red-cube", "red", 43, 18, 6),
        ("green-cube", "green", 25, 43, 8), ("yellow-cube", "yellow", 47, 44, 4),
    ),
    "tall_and_short": (
        ("green-cube", "green", 19, 40, 10), ("yellow-cube", "yellow", 45, 20, 3),
        ("blue-cube", "blue", 42, 44, 6),
    ),
    # Near-touching bodies make the rear object partly hidden from the top-down camera.
    "occluded_pair": (
        ("blue-cube", "blue", 29, 30, 6), ("yellow-cube", "yellow", 34, 30, 6),
        ("red-cube", "red", 48, 46, 5),
    ),
    # Targets near opposing table edges exercise reach and camera coverage.
    "edge_to_edge": (
        ("yellow-cube", "yellow", 9, 10, 4), ("blue-cube", "blue", 51, 14, 7),
        ("red-cube", "red", 12, 49, 6), ("green-cube", "green", 49, 48, 9),
    ),
    # A compact arrangement creates close neighbors without physical overlap.
    "dense_cluster": (
        ("red-cube", "red", 27, 24, 5), ("green-cube", "green", 34, 24, 8),
        ("blue-cube", "blue", 27, 32, 3), ("yellow-cube", "yellow", 35, 33, 10),
    ),
    "height_variety": (
        ("blue-cube", "blue", 21, 38, 3), ("yellow-cube", "yellow", 40, 18, 10),
        ("red-cube", "red", 48, 42, 4), ("green-cube", "green", 18, 15, 8),
    ),
}


def scenario_names() -> tuple[str, ...]:
    return tuple(_BASE)


def make_scenario(name: str = "two_object_sort", seed: int = 0, variation_cm: float = 0.0) -> Scenario:
    """Create a reproducible scene, optionally applying bounded position jitter.

    Jitter stays inside the workspace with a 7 cm edge margin. Object identity,
    color, dimensions, and goal are stable across calls with the same arguments.
    """
    if name not in _BASE:
        raise ValueError(f"unknown scenario {name!r}; choose from {', '.join(_BASE)}")
    if variation_cm < 0 or variation_cm > 6:
        raise ValueError("variation_cm must be between 0 and 6")
    rng = random.Random((seed, name).__repr__())
    objs = []
    for obj_id, color, x, y, height in _BASE[name]:
        if variation_cm:
            x += rng.uniform(-variation_cm, variation_cm)
            y += rng.uniform(-variation_cm, variation_cm)
        objs.append((obj_id, color, round(x, 3), round(y, 3), height))
    target_id = objs[0][0]
    # Deliberately use an unoccupied drop zone in the far half of the table.
    goal = (54.0, 8.0)
    return Scenario(name, tuple(objs), target_id, goal)


@dataclass(frozen=True)
class PlacementEvaluation:
    object_id: str
    target_xy_cm: tuple[float, float]
    actual_xy_cm: tuple[float, float]
    distance_cm: float
    success: bool


def evaluate_placement(sim, object_id: str, target_xy_cm: tuple[float, float], tolerance_cm: float = 5.0) -> PlacementEvaluation:
    """Score final rigid-body position from physics state, independent of vision."""
    if tolerance_cm < 0:
        raise ValueError("tolerance_cm must be non-negative")
    obj = next((item for item in sim.objects if item.object_id == object_id), None)
    if obj is None:
        raise ValueError(f"unknown object_id {object_id!r}")
    pos, _ = sim.p.getBasePositionAndOrientation(obj.body_id, physicsClientId=sim.client)
    actual = ((pos[0] - WORKSPACE_ORIGIN_M[0]) * 100, (pos[1] - WORKSPACE_ORIGIN_M[1]) * 100)
    distance = ((actual[0] - target_xy_cm[0]) ** 2 + (actual[1] - target_xy_cm[1]) ** 2) ** 0.5
    return PlacementEvaluation(object_id, target_xy_cm, actual, distance, distance <= tolerance_cm)
