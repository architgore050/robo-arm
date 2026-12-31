from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Any

Color = Literal["red", "blue", "green", "yellow"]


@dataclass(frozen=True)
class CameraInfo:
    width: int
    height: int
    near_m: float
    far_m: float
    view_matrix: tuple[float, ...]
    projection_matrix: tuple[float, ...]
    eye_m: tuple[float, float, float]
    target_m: tuple[float, float, float]
    fov_deg: float
    table_z_m: float
    workspace_origin_m: tuple[float, float]


@dataclass(frozen=True)
class CameraFrame:
    frame_id: int
    captured_at: float
    rgb: Any
    depth_m: Any
    segmentation_ids: Any
    camera: CameraInfo
    auxiliary_frames: tuple[CameraFrame, ...] = ()


@dataclass(frozen=True)
class ObjectEstimate:
    object_id: str
    color: Color
    x_cm: float
    y_cm: float
    height_cm: float
    width_cm: float
    confidence: float
    depth_valid: bool
    segmentation_id: int


@dataclass(frozen=True)
class Observation:
    frame: CameraFrame
    objects: tuple[ObjectEstimate, ...]


@dataclass(frozen=True)
class Action:
    kind: Literal["move", "gripper", "done"]
    x_cm: float | None = None
    y_cm: float | None = None
    z_cm: float | None = None
    state: Literal["open", "closed"] | None = None
    object_id: str | None = None
    goal_xy_cm: tuple[float, float] | None = None


@dataclass(frozen=True)
class ActionResult:
    accepted: bool
    detail: str
