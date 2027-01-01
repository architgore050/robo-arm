"""Physics-state checks for completed pick, place, and release operations."""
from __future__ import annotations

from dataclasses import dataclass
import math

from .constants import WORKSPACE_ORIGIN_M


@dataclass(frozen=True)
class PlacementVerification:
    success: bool
    released: bool
    at_target: bool
    on_table: bool
    stationary: bool
    distance_cm: float
    detail: str


# Default XY window of the strict done-claim oracle below; distinct from
# scenarios.evaluate_placement's 5 cm catalog score (#23).
STRICT_PLACEMENT_TOLERANCE_CM = 3.0


def verify_placement(sim, object_id: str, target_xy_cm: tuple[float, float], *,
                     tolerance_cm: float = STRICT_PLACEMENT_TOLERANCE_CM, height_tolerance_cm: float = 1.5,
                     max_linear_speed_m_s: float = 0.03,
                     max_angular_speed_rad_s: float = 0.5) -> PlacementVerification:
    """Verify release and placement from Bullet state, without model-provided claims.

    The target uses the simulator's workspace coordinates. Success requires the
    named object to be released, horizontally near the target, supported at the
    table surface, and moving slowly at the instant of inspection.
    """
    obj = next((item for item in sim.objects if item.object_id == object_id), None)
    if obj is None:
        raise ValueError(f"unknown object_id: {object_id}")
    p = sim.p
    pos, _ = p.getBasePositionAndOrientation(obj.body_id, physicsClientId=sim.client)
    linear, angular = p.getBaseVelocity(obj.body_id, physicsClientId=sim.client)
    x_cm, y_cm = (pos[0] - WORKSPACE_ORIGIN_M[0]) * 100, (pos[1] - WORKSPACE_ORIGIN_M[1]) * 100
    distance_cm = math.hypot(x_cm - target_xy_cm[0], y_cm - target_xy_cm[1])
    released = sim.held is None and sim._grasp_constraint is None
    at_target = distance_cm <= tolerance_cm
    expected_center_z = sim.table_z + obj.height_cm / 200
    on_table = abs(pos[2] - expected_center_z) * 100 <= height_tolerance_cm
    stationary = (math.sqrt(sum(v * v for v in linear)) <= max_linear_speed_m_s and
                  math.sqrt(sum(v * v for v in angular)) <= max_angular_speed_rad_s)
    success = released and at_target and on_table and stationary
    failed = [name for name, passed in (("released", released), ("at target", at_target),
              ("on table", on_table), ("stationary", stationary)) if not passed]
    detail = "placement verified" if success else "placement failed: " + ", ".join(failed)
    return PlacementVerification(success, released, at_target, on_table, stationary, distance_cm, detail)
