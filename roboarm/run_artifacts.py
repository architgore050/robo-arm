"""Per-run artifact recording for model episodes.

A :class:`RunRecorder` writes everything needed to reconstruct a
``roboarm.harness.run_episode`` episode offline: a JSON manifest/summary,
a human-readable ``summary.md``, an append-only ``events.jsonl`` timeline
(flushed per event), and per-turn RGB PNGs plus depth/segmentation
``.npz`` arrays named by turn, frame, and view.

Two kinds of data live side by side in the events file:

* model-visible/model-produced data (observations, request traces, parsed
  actions, results, rejection feedback) -- exactly what the harness saw; and
* ``diagnostic_ground_truth`` -- simulator truth captured offline for
  diagnosis (true object poses, achieved vs commanded end-effector pose,
  fingertip heights, held/contact state). It is labelled
  ``not_model_visible`` and is *never* fed to the model: the harness only
  writes it here after the fact and the prompt/sensor summary built by
  ``roboarm.intent`` is unchanged.

Secrets are redacted before anything is written: credential-like mapping
keys become ``[REDACTED]``, and string values have environment credential
values and bearer tokens scrubbed. ``roboarm`` never imports ``benchmarks``;
the benchmark recorder keeps its own format and tests.
"""
from __future__ import annotations

import json
import math
import os
import re
import struct
import subprocess
import uuid
import zlib
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import numpy as np

from .settings import API_KEY_ENV, BASE_URL, MODEL, MODEL_INPUT_MODALITIES, MODEL_STRUCTURED_OUTPUT, REQUIRE_IMAGE_INPUT


_FORBIDDEN_KEYS = {
    "authorization", "api_key", "apikey", "openai_api_key", "access_token",
    "x-opencode-session", "session_id", "cookie", "password", "secret",
    "headers",
}
_SECRET_ENV_NAMES = (API_KEY_ENV, "OPENCODE_SESSION_ID")
_SECRET_ENV_HINTS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "AUTHORIZATION")
_REDACTED = "[REDACTED]"
_BEARER_RE = re.compile(r"(?i)\bBearer\s+\S+")
# Workspace geometry shared with TableSim (sim.py): front-left table corner
# sits at world (0.15, -0.3) m and the tabletop surface is at table_z.
_WORKSPACE_ORIGIN_M = (0.15, -0.3)
_DEFAULT_TABLE_Z_M = 0.625


def _secret_values() -> list[str]:
    values: set[str] = set()
    for name, value in os.environ.items():
        upper = name.upper()
        if value and len(value) >= 4 and (
            name in _SECRET_ENV_NAMES or any(hint in upper for hint in _SECRET_ENV_HINTS)
        ):
            values.add(value)
    return sorted(values, key=len, reverse=True)


def _redact_text(text: str) -> str:
    for secret in _secret_values():
        text = text.replace(secret, _REDACTED)
    return _BEARER_RE.sub(f"Bearer {_REDACTED}", text)


def sanitize(value: Any) -> Any:
    """Return a JSON-safe copy with credential material redacted."""
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            key_text = _redact_text(str(key))
            if str(key).lower() in _FORBIDDEN_KEYS:
                cleaned[key_text] = _REDACTED
            else:
                cleaned[key_text] = sanitize(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        return sanitize(asdict(value))
    if isinstance(value, np.ndarray):
        return sanitize(value.tolist())
    if isinstance(value, np.generic):
        return sanitize(value.item())
    if isinstance(value, Path):
        return _redact_text(str(value))
    if isinstance(value, str):
        return _redact_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if hasattr(value, "__dict__"):
        return sanitize(vars(value))
    return _redact_text(str(value))


def _json_default(value: Any) -> Any:
    if hasattr(value, "as_dict"):
        return value.as_dict()
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(sanitize(value), indent=2, sort_keys=True, default=_json_default) + "\n",
        encoding="utf-8",
    )


def _git_revision() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True,
            text=True, timeout=2,
        ).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _png_bytes(rgb: Any) -> bytes:
    """Encode uint8 RGB pixels as PNG using stdlib (same approach as intent)."""
    arr = np.asarray(rgb)
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError(f"expected an HxWx3 RGB array, got shape {arr.shape}")
    arr = np.ascontiguousarray(arr[:, :, :3])
    h, w = arr.shape[0], arr.shape[1]
    raw = b"".join(b"\x00" + arr[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def task_slug(task: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(task).lower()).strip("-")
    slug = slug[:60].strip("-")
    return slug or "task"


def default_run_dir(task: str, *, base: str | Path = Path("artifacts/runs"),
                    now: datetime | None = None) -> Path:
    """Timestamped default directory: ``artifacts/runs/<timestamp>-<slug>-<rand>/``."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return Path(base) / f"{stamp}-{task_slug(task)}-{uuid.uuid4().hex[:6]}"


def _camera_summary(info: Any) -> dict[str, Any]:
    if info is None:
        return {}
    return {
        "width": getattr(info, "width", None),
        "height": getattr(info, "height", None),
        "near_m": getattr(info, "near_m", None),
        "far_m": getattr(info, "far_m", None),
        "fov_deg": getattr(info, "fov_deg", None),
        "eye_m": getattr(info, "eye_m", None),
        "target_m": getattr(info, "target_m", None),
        "view_matrix": getattr(info, "view_matrix", None),
        "projection_matrix": getattr(info, "projection_matrix", None),
        "table_z_m": getattr(info, "table_z_m", None),
        "workspace_origin_m": getattr(info, "workspace_origin_m", None),
    }


def _object_summary(obj: Any) -> dict[str, Any]:
    if is_dataclass(obj) and not isinstance(obj, type):
        return sanitize(asdict(obj))
    if hasattr(obj, "__dict__"):
        return sanitize({k: v for k, v in vars(obj).items() if not k.startswith("_")})
    fields = ("object_id", "color", "x_cm", "y_cm", "height_cm", "width_cm",
              "confidence", "depth_valid", "segmentation_id")
    return {name: getattr(obj, name, None) for name in fields}


def _workspace_pose(pos_m: Any, table_z_m: float) -> dict[str, Any]:
    x, y, z = (float(pos_m[0]), float(pos_m[1]), float(pos_m[2]))
    return {
        "world_m": [x, y, z],
        "workspace_cm": [
            round((x - _WORKSPACE_ORIGIN_M[0]) * 100, 3),
            round((y - _WORKSPACE_ORIGIN_M[1]) * 100, 3),
        ],
        "z_above_table_cm": round((z - table_z_m) * 100, 3),
    }


def _action_dict(action: Any) -> dict[str, Any]:
    if action is None:
        return {}
    if is_dataclass(action) and not isinstance(action, type):
        return sanitize(asdict(action))
    return sanitize(action)


def capture_diagnostic_ground_truth(sim: Any, commanded_action: Any = None) -> dict[str, Any]:
    """Snapshot simulator truth for offline diagnosis (never model-visible).

    Safe with partial/fake sims: each subsection degrades to an ``errors``
    entry instead of raising, so logging can never break an episode.
    """
    gt: dict[str, Any] = {"not_model_visible": True, "available": False}
    errors: list[str] = []
    try:
        table_z = float(getattr(sim, "table_z", _DEFAULT_TABLE_Z_M))
    except (TypeError, ValueError):
        table_z = _DEFAULT_TABLE_Z_M
    gt["table_z_m"] = table_z

    commanded: dict[str, Any] = {"action": _action_dict(commanded_action)}
    commanded_move = None
    if commanded_action is not None and getattr(commanded_action, "kind", None) == "move":
        try:
            x, y, z = (float(commanded_action.x_cm), float(commanded_action.y_cm),
                       float(commanded_action.z_cm))
            # Mirrors TableSim.execute: API z is bottom clearance and the
            # Panda grasp target sits 2 cm below it.
            target_m = [0.15 + x / 100, -0.3 + y / 100, table_z + z / 100 - 0.02]
            commanded_move = {"workspace_cm": [x, y], "z_cm": z, "ee_target_world_m": target_m}
            commanded["move_target"] = commanded_move
            commanded["commanded_orientation_euler_rad"] = [math.pi, 0.0, 0.0]
        except (TypeError, ValueError, AttributeError) as exc:
            errors.append(f"commanded move: {exc}")
    if commanded_action is not None:
        gt["commanded"] = commanded

    p = getattr(sim, "p", None)
    robot = getattr(sim, "robot", None)
    if p is None or robot is None:
        gt["errors"] = errors + ["simulator unavailable for diagnostic capture"]
        return sanitize(gt)
    client = getattr(sim, "client", None)

    def link_pose(link: int) -> dict[str, Any]:
        state = p.getLinkState(robot, link, computeForwardKinematics=True, physicsClientId=client)
        pose = _workspace_pose(state[4], table_z)
        pose["link"] = int(link)
        return pose

    try:
        ee_link = int(getattr(sim, "ee_link", 11))
        ee = link_pose(ee_link)
        try:
            state = p.getLinkState(robot, ee_link, computeForwardKinematics=True, physicsClientId=client)
            orn = state[5]
            try:
                euler = p.getEulerFromQuaternion(orn)
            except TypeError:
                euler = p.getEulerFromQuaternion(orn, physicsClientId=client)
            ee["orientation_euler_rad"] = [float(v) for v in euler]
            ee["orientation_quat_xyzw"] = [float(v) for v in orn]
            if commanded_move is not None:
                ee["commanded_orientation_euler_rad"] = [math.pi, 0.0, 0.0]
        except Exception as exc:  # orientation is best-effort diagnostic detail
            ee["orientation_error"] = f"{type(exc).__name__}: {exc}"
        if commanded_move is not None:
            target = commanded_move["ee_target_world_m"]
            ee["position_error_vs_commanded_cm"] = round(
                math.dist(ee["world_m"], target) * 100, 3)
            ee["delta_vs_commanded_ee_target_cm"] = [
                round((ee["world_m"][i] - target[i]) * 100, 3) for i in range(3)]
        gt["end_effector"] = ee
        gt["available"] = True
    except Exception as exc:
        errors.append(f"end_effector: {type(exc).__name__}: {exc}")

    try:
        fingers = []
        for link in (getattr(sim, "gripper_joints", None) or [9, 10]):
            try:
                fingers.append(link_pose(int(link)))
            except Exception as exc:
                fingers.append({"link": int(link), "error": f"{type(exc).__name__}: {exc}"})
        gt["fingertips"] = fingers
    except Exception as exc:
        errors.append(f"fingertips: {type(exc).__name__}: {exc}")

    objects: list[dict[str, Any]] = []
    try:
        for obj in getattr(sim, "objects", ()) or ():
            try:
                body_id = int(obj.body_id)
                pos, orn = p.getBasePositionAndOrientation(body_id, physicsClientId=client)
                entry = {
                    "object_id": getattr(obj, "object_id", None),
                    "color": getattr(obj, "color", None),
                    "body_id": body_id,
                    "height_cm": getattr(obj, "height_cm", None),
                    **_workspace_pose(pos, table_z),
                    "orientation_quat_xyzw": [float(v) for v in orn] if orn is not None else None,
                }
                objects.append(entry)
            except Exception as exc:
                objects.append({
                    "object_id": getattr(obj, "object_id", None),
                    "body_id": getattr(obj, "body_id", None),
                    "error": f"{type(exc).__name__}: {exc}",
                })
        gt["objects"] = objects
    except Exception as exc:
        errors.append(f"objects: {type(exc).__name__}: {exc}")

    held = getattr(sim, "held", None)
    gt["held_object_id"] = getattr(held, "object_id", None) if held is not None else None
    gt["grasp_constraint_active"] = getattr(sim, "_grasp_constraint", None) is not None
    try:
        contacts = p.getContactPoints(bodyA=robot, physicsClientId=client) or ()
        touching = sorted({int(c[2]) for c in contacts
                           if isinstance(c[2], (int, np.integer))})
        scene_ids = {int(o.body_id) for o in (getattr(sim, "objects", ()) or ())
                     if hasattr(o, "body_id")}
        gt["contacting_body_ids"] = touching
        gt["contacting_object_ids"] = [bid for bid in touching if bid in scene_ids]
    except Exception as exc:
        errors.append(f"contacts: {type(exc).__name__}: {exc}")

    if errors:
        gt["errors"] = errors
    return sanitize(gt)


class RunRecorder:
    """Writes one episode's manifest, events timeline, images, and summary."""

    def __init__(self, directory: str | Path, manifest: Mapping[str, Any]):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "images").mkdir(parents=True, exist_ok=True)
        (self.directory / "sensors").mkdir(parents=True, exist_ok=True)
        self.events_path = self.directory / "events.jsonl"
        self.manifest = sanitize(dict(manifest))
        _write_json(self.directory / "manifest.json", self.manifest)
        self._event_count = 0
        self._finished = False
        self._summary: dict[str, Any] | None = None
        self._frame_turn: dict[int, int] = {}
        self.turns_started = 0
        self.model_requests = 0
        self.request_attempts = 0
        self.request_retries = 0
        self.actions_executed = 0
        self.accepted_actions = 0
        self.rejected_decisions = 0
        self._model_latency_total_s = 0.0
        self._events = self.events_path.open("a", encoding="utf-8")
        self._append("episode_start", None, {
            "task": self.manifest.get("task"),
            "task_prompt": self.manifest.get("task_prompt"),
            "model_id": self.manifest.get("model_id"),
        })

    # -- low-level event writing -------------------------------------------
    def _append(self, kind: str, turn: int | None, payload: Mapping[str, Any] | None = None,
                diagnostic: Mapping[str, Any] | None = None) -> None:
        event: dict[str, Any] = {
            "event_index": self._event_count,
            "kind": kind,
            "turn": turn,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        if payload:
            event.update(dict(payload))
        if diagnostic is not None:
            clean = sanitize(dict(diagnostic))
            clean["not_model_visible"] = True
            event["diagnostic_ground_truth"] = clean
        self._event_count += 1
        self._events.write(json.dumps(sanitize(event), sort_keys=True, default=_json_default) + "\n")
        self._events.flush()

    def close(self) -> None:
        if not self._events.closed:
            self._events.close()

    # -- per-turn records ---------------------------------------------------
    def record_observation(self, turn: int, observation: Any, *,
                           diagnostic: Mapping[str, Any] | None = None,
                           stage: str = "pre_action") -> dict[str, Any]:
        frame = getattr(observation, "frame", None)
        frame_id = getattr(frame, "frame_id", None)
        if isinstance(frame_id, int):
            self._frame_turn[frame_id] = turn
        self.turns_started = max(self.turns_started, int(turn))

        views: list[tuple[str, Any]] = [("primary_workspace", frame)]
        for index, aux in enumerate(getattr(frame, "auxiliary_frames", ()) or ()):
            views.append((f"wrist_auxiliary_{index}", aux))

        images: list[dict[str, Any]] = []
        sensor_arrays: dict[str, Any] = {}
        if frame is not None:
            sensor_arrays["rgb"] = getattr(frame, "rgb", None)
            sensor_arrays["depth_m"] = getattr(frame, "depth_m", None)
            sensor_arrays["segmentation_ids"] = getattr(frame, "segmentation_ids", None)
        for index, (view_name, view_frame) in enumerate(views):
            prefix = "rgb" if index == 0 else f"auxiliary_{index - 1}"
            view_frame_id = getattr(view_frame, "frame_id", frame_id)
            entry: dict[str, Any] = {"view": view_name, "frame_id": view_frame_id}
            rgb = getattr(view_frame, "rgb", None) if view_frame is not None else None
            if rgb is not None:
                try:
                    arr = np.asarray(rgb)
                    entry["width_px"] = int(arr.shape[1]) if arr.ndim >= 2 else None
                    entry["height_px"] = int(arr.shape[0]) if arr.ndim >= 1 else None
                    safe_stage = "".join(c if c.isalnum() or c in "._-" else "_" for c in str(stage))
                    stem = f"turn-{turn:03d}-{safe_stage}-frame{view_frame_id}-{{view}}"
                    if view_frame_id is None:
                        stem = f"turn-{turn:03d}-{safe_stage}-{{view}}"
                    rel = f"images/{stem.format(view=view_name)}.png"
                    (self.directory / rel).write_bytes(_png_bytes(arr))
                    entry["path"] = rel
                except Exception as exc:
                    entry["image_error"] = f"{type(exc).__name__}: {exc}"
            else:
                entry["image_error"] = "no rgb array on frame"
            if view_frame is not None:
                if index > 0:
                    sensor_arrays[f"{prefix}_rgb"] = rgb
                    sensor_arrays[f"{prefix}_depth_m"] = getattr(view_frame, "depth_m", None)
                    sensor_arrays[f"{prefix}_segmentation_ids"] = getattr(
                        view_frame, "segmentation_ids", None)
            images.append(entry)

        sensor_file = None
        usable = {k: v for k, v in sensor_arrays.items() if v is not None}
        if usable:
            try:
                arrays = {}
                for key, value in usable.items():
                    arr = np.asarray(value)
                    if key.endswith("rgb"):
                        arrays[key] = arr.astype(np.uint8) if arr.dtype != np.uint8 else arr
                    elif key.endswith("depth_m"):
                        arrays[key] = arr.astype(np.float32)
                    else:
                        arrays[key] = arr.astype(np.int32)
                name = f"turn-{turn:03d}-frame{frame_id}-sensors.npz" if frame_id is not None \
                    else f"turn-{turn:03d}-sensors.npz"
                np.savez_compressed(self.directory / "sensors" / name, **arrays)
                sensor_file = f"sensors/{name}"
            except Exception:
                sensor_file = None

        payload = {
            "stage": stage,
            "frame_id": frame_id,
            "captured_at": getattr(frame, "captured_at", None),
            "objects": [
                _object_summary(o) for o in (getattr(observation, "objects", ()) or ())],
            "camera": _camera_summary(getattr(frame, "camera", None)),
            "auxiliary_cameras": [
                {
                    "frame_id": getattr(aux, "frame_id", None),
                    "captured_at": getattr(aux, "captured_at", None),
                    "camera": _camera_summary(getattr(aux, "camera", None)),
                }
                for _, aux in views[1:]
            ],
            "images": images,
            "sensor_file": sensor_file,
        }
        self._append("observation", turn, payload, diagnostic)
        return {"images": images, "sensor_file": sensor_file}

    def record_model_event(self, turn: int | None, event: Mapping[str, Any], *,
                           diagnostic: Mapping[str, Any] | None = None) -> None:
        if isinstance(event, Mapping):
            self.model_requests += 1
            attempts = int(event.get("attempts", 0) or 0)
            retries = event.get("retry_count")
            retries = int(retries) if retries is not None else max(0, attempts - 1)
            self.request_attempts += attempts
            self.request_retries += max(0, retries)
            latency = event.get("latency_seconds")
            if isinstance(latency, (int, float)):
                self._model_latency_total_s += float(latency)
        self._append("model_request", turn, dict(event) if isinstance(event, Mapping) else {"event": event},
                     diagnostic)

    def on_request(self, event: Mapping[str, Any]) -> None:
        frame_id = event.get("frame_id") if isinstance(event, Mapping) else None
        turn = self._frame_turn.get(frame_id) if isinstance(frame_id, int) else None
        self.record_model_event(turn, event)

    def record_action_result(self, turn: int, action: Any, result: Any, *,
                             batch_index: int | None = None, batch_size: int | None = None,
                             diagnostic: Mapping[str, Any] | None = None,
                             simulation_s: float | None = None) -> None:
        self.actions_executed += 1
        accepted = bool(getattr(result, "accepted", False))
        if accepted:
            self.accepted_actions += 1
        self._append("action_result", turn, {
            "batch_index": batch_index,
            "batch_size": batch_size,
            "action": _action_dict(action),
            "accepted": accepted,
            "detail": getattr(result, "detail", None),
            "simulation_s": simulation_s,
        }, diagnostic)

    def on_action_result(self, turn: int, action: Any, result: Any) -> None:
        self.record_action_result(turn, action, result)

    def record_rejection(self, turn: int, action: Any, reason: str, *,
                         feedback: str | None = None,
                         diagnostic: Mapping[str, Any] | None = None) -> None:
        self.rejected_decisions += 1
        self._append("rejection", turn, {
            "action": _action_dict(action),
            "accepted": False,
            "reason": reason,
            "feedback_to_model": feedback,
        }, diagnostic)

    def record_verification(self, turn: int, action: Any, verification: Any, *,
                            diagnostic: Mapping[str, Any] | None = None) -> None:
        payload = {"verification": sanitize(verification)}
        if is_dataclass(verification) and not isinstance(verification, type):
            data = asdict(verification)
            payload["success"] = bool(data.get("success"))
            payload["distance_cm"] = data.get("distance_cm")
            payload["detail"] = data.get("detail")
        payload["action"] = _action_dict(action)
        self._append("verification", turn, payload, diagnostic)

    # -- terminal summary ---------------------------------------------------
    def finish(self, *, success: bool, outcome_kind: str, verification: Any = None,
               error: Any = None, wall_seconds: float | None = None,
               timings: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if self._finished and self._summary is not None:
            return self._summary
        self._finished = True
        if isinstance(error, BaseException):
            error_type = type(error).__name__
            error_message = str(error)
        elif error is not None:
            error_type, error_message = None, str(error)
        else:
            error_type = error_message = None

        verification_data = sanitize(verification) if verification is not None else None
        summary: dict[str, Any] = {
            "task": self.manifest.get("task"),
            "task_prompt": self.manifest.get("task_prompt", self.manifest.get("task")),
            "model_id": self.manifest.get("model_id"),
            "model_modalities": self.manifest.get("model_modalities"),
            "input_modality": self.manifest.get("input_modality"),
            "structured_output": self.manifest.get("structured_output"),
            "image_enabled": self.manifest.get("image_enabled"),
            "scenario": self.manifest.get("scenario"),
            "seed": self.manifest.get("seed"),
            "variation_cm": self.manifest.get("variation_cm"),
            "max_turns": self.manifest.get("max_turns"),
            "gui": self.manifest.get("gui"),
            "git_revision": self.manifest.get("git_revision"),
            "started_at_utc": self.manifest.get("started_at_utc"),
            "ended_at_utc": datetime.now(timezone.utc).isoformat(),
            "success": bool(success),
            "outcome": outcome_kind,
            "outcome_kind": outcome_kind,
            "error_type": error_type,
            "error_message": error_message,
            "error": f"{error_type}: {error_message}" if error_type else error_message,
            "verification": verification_data,
            "final_distance_cm": (
                verification_data.get("distance_cm") if isinstance(verification_data, Mapping) else None),
            "counts": {
                "turns": self.turns_started,
                "observations": self.turns_started,
                "model_requests": self.model_requests,
                "request_attempts": self.request_attempts,
                "request_retries": self.request_retries,
                "actions_executed": self.actions_executed,
                "accepted_actions": self.accepted_actions,
                "rejected_decisions": self.rejected_decisions,
            },
            "timings": {
                **dict(timings or {}),
                "wall_seconds": wall_seconds,
                "total_model_latency_s": round(self._model_latency_total_s, 6),
            },
            "events_file": "events.jsonl",
            "manifest_file": "manifest.json",
            "images_dir": "images",
            "sensors_dir": "sensors",
        }
        self._summary = sanitize(summary)
        try:
            self._append("episode_end", None, self._summary)
            _write_json(self.directory / "summary.json", self._summary)
            (self.directory / "summary.md").write_text(
                self._render_summary_markdown(self._summary), encoding="utf-8")
        finally:
            self.close()
        return self._summary

    def _render_summary_markdown(self, summary: Mapping[str, Any]) -> str:
        counts = summary.get("counts") or {}
        timings = summary.get("timings") or {}
        verification = summary.get("verification") or {}
        lines = [
            "# RoboArm run summary",
            "",
            f"- Outcome: `{summary.get('outcome')}` (success={summary.get('success')})",
        ]
        if summary.get("final_distance_cm") is not None:
            lines.append(f"- Final distance to goal: {summary['final_distance_cm']} cm")
        if verification.get("detail"):
            lines.append(f"- Verification: {verification['detail']}")
        if summary.get("error"):
            lines.append(f"- Error: {summary['error']}")
        lines += [
            f"- Model: `{summary.get('model_id')}` modalities={summary.get('model_modalities')} "
            f"input={summary.get('input_modality')} structured_output={summary.get('structured_output')}",
            f"- Scenario: {summary.get('scenario')} seed={summary.get('seed')} "
            f"variation_cm={summary.get('variation_cm')} max_turns={summary.get('max_turns')} gui={summary.get('gui')}",
            f"- Git revision: {summary.get('git_revision')}",
            f"- Started: {summary.get('started_at_utc')}  Ended: {summary.get('ended_at_utc')}",
            "",
            "## Task prompt",
            "",
            str(summary.get("task_prompt") or ""),
            "",
            "## Counts and timings",
            "",
            f"- Turns: {counts.get('turns')}  Model requests: {counts.get('model_requests')}  "
            f"Request attempts: {counts.get('request_attempts')}  Retries: {counts.get('request_retries')}",
            f"- Actions executed: {counts.get('actions_executed')}  "
            f"Accepted: {counts.get('accepted_actions')}  Rejected decisions: {counts.get('rejected_decisions')}",
            f"- Wall seconds: {timings.get('wall_seconds')}  "
            f"Perception s: {timings.get('perception_s')}  Inference s: {timings.get('inference_s')}  "
            f"Simulation s: {timings.get('simulation_s')}  Model latency s: {timings.get('total_model_latency_s')}",
            "",
            "## How to read this directory",
            "",
            "- `events.jsonl` -- append-only per-turn timeline: observation -> model_request -> "
            "action_result/rejection/verification -> episode_end.",
            "- `images/` -- per-turn RGB PNGs (`turn-NNN-<stage>-frameNNNN-<view>.png`); `sensors/` holds "
            "matching RGB/depth/segmentation `.npz` arrays.",
            "- `manifest.json` -- settings snapshot taken at episode start; `summary.json` -- this "
            "file in machine-readable form.",
            "- Events may carry `diagnostic_ground_truth` (simulator truth, "
            "`not_model_visible: true`). That section is offline diagnosis only and was never "
            "included in the model prompt or sensor summary.",
            "",
        ]
        return "\n".join(lines)


def create_run_recorder(directory: str | Path, *, task: str, model_id: str,
                        modalities: Any = None, image_enabled: bool = True,
                        structured_output: bool = True, scenario: str = "two_object_sort",
                        seed: int = 0, variation_cm: float = 0.0, max_turns: int = 24,
                        gui: bool = False, prompt_version: str | None = None,
                        target_id: str | None = None,
                        goal_xy_cm: Any = None) -> RunRecorder:
    """Build a recorder with the standard sanitized settings manifest."""
    if model_id == MODEL:
        modal = sorted(MODEL_INPUT_MODALITIES)
    elif modalities:
        modal = sorted(str(m) for m in modalities)
    else:
        modal = ["image", "text"] if image_enabled else ["text"]
    manifest: dict[str, Any] = {
        "task": task,
        "task_prompt": task,
        "model_id": model_id,
        "model_modalities": modal,
        "input_modality": "rgb+sensor_summary" if image_enabled else "sensor_summary_only",
        "image_enabled": bool(image_enabled),
        "structured_output": bool(structured_output),
        "prompt_version": prompt_version,
        "scenario": scenario,
        "seed": seed,
        "variation_cm": variation_cm,
        "max_turns": max_turns,
        "gui": bool(gui),
        "target_id": target_id,
        "goal_xy_cm": list(goal_xy_cm) if goal_xy_cm is not None else None,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_revision": _git_revision(),
        "endpoint_host": urlparse(BASE_URL).hostname,
        "settings": {
            "default_model": MODEL,
            "default_model_input_modalities": sorted(MODEL_INPUT_MODALITIES),
            "default_model_structured_output": MODEL_STRUCTURED_OUTPUT,
            "require_image_input": REQUIRE_IMAGE_INPUT,
            "api_key_env": API_KEY_ENV,  # name only; the value is never recorded
            "endpoint_host": urlparse(BASE_URL).hostname,
        },
    }
    return RunRecorder(directory, manifest)
