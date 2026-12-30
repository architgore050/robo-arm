"""Object estimates derived from camera segmentation and metric depth."""
import numpy as np

from .sim import COLORS
from .types import ObjectEstimate, Observation


def perceive(frame) -> Observation:
    rgb = np.asarray(frame.rgb)
    depth = np.asarray(frame.depth_m)
    seg = np.asarray(frame.segmentation_ids, dtype=np.int32)
    h, w = seg.shape
    info = frame.camera
    view = np.asarray(info.view_matrix).reshape((4, 4), order="F")
    projection = np.asarray(info.projection_matrix).reshape((4, 4), order="F")
    inverse = np.linalg.inv(projection @ view)
    near, far = info.near_m, info.far_m
    zbuf = (far - far * near / depth) / (far - near)
    rows, cols = np.indices((h, w))
    clip = np.stack((2 * (cols + .5) / w - 1, 1 - 2 * (rows + .5) / h, 2 * zbuf - 1, np.ones_like(zbuf)), axis=-1)
    world = clip @ inverse.T
    world = world[..., :3] / world[..., 3:4]
    instances = seg & ((1 << 24) - 1)
    estimates = []
    color_rgb = {name: rgb_value for name, (_, rgb_value) in COLORS.items()}
    for body_id in np.unique(instances):
        if body_id < 0:
            continue
        mask = instances == body_id
        valid = mask & np.isfinite(depth) & (depth >= near) & (depth <= far)
        count = int(valid.sum())
        if count < 5:
            continue
        # Classify the visual material from the rendered pixels, while keeping
        # the segmentation ID as the stable instance identity.
        color = tuple(np.median(rgb[mask], axis=0).astype(int).tolist())
        name = min(color_rgb, key=lambda known: sum((a-b) ** 2 for a, b in zip(color, color_rgb[known])))
        # Ignore table, robot links, and background by requiring a close match
        # to one of the deliberately saturated scene-object materials.
        if sum((a-b) ** 2 for a, b in zip(color, color_rgb[name])) > 12000:
            continue
        ys, xs = np.nonzero(valid)
        points = world[valid]
        center = np.median(points, axis=0)
        x_cm = (center[0] - info.workspace_origin_m[0]) * 100
        y_cm = (center[1] - info.workspace_origin_m[1]) * 100
        height_cm = max(0.0, (center[2] - info.table_z_m) * 100)
        focal_px = h / (2 * np.tan(np.deg2rad(info.fov_deg) / 2))
        width_cm = float((xs.max() - xs.min() + 1) * np.median(depth[valid]) / focal_px * 100)
        estimates.append(ObjectEstimate(f"body-{body_id}", name, float(x_cm), float(y_cm), float(height_cm), width_cm,
            min(1.0, count / 30), True, int(body_id)))
    return Observation(frame, tuple(estimates))
