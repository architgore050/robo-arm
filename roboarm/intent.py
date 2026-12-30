"""Perception-conditioned, bounded next-action decisions through OpenCode Go."""
import base64
import json
import os
import struct
import urllib.error
import urllib.request
import uuid
import zlib

from .settings import API_KEY_ENV, BASE_URL, MODEL, MODEL_INPUT_MODALITIES, load_local_env
from .types import Action, Observation

load_local_env()
_SESSION_ID = os.getenv("OPENCODE_SESSION_ID", "").strip() or str(uuid.uuid4())


def _png_bytes(rgb) -> bytes:
    """Encode uint8 RGB pixels as PNG using stdlib, avoiding image package coupling."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def choose_action(task: str, observation: Observation) -> Action | None:
    """Ask the image-capable model for one next action from this camera frame."""
    if "image" not in MODEL_INPUT_MODALITIES:
        raise RuntimeError(f"configured OpenCode model {MODEL} does not declare image input support")
    load_local_env()
    key = os.getenv(API_KEY_ENV, "").strip()
    if not key:
        raise RuntimeError(f"{API_KEY_ENV} is not set; configure it in the environment or .env")
    frame = observation.frame
    details = [{"id": o.object_id, "color": o.color, "workspace_cm": [round(o.x_cm, 1), round(o.y_cm, 1)],
        "height_cm": round(o.height_cm, 1), "width_cm": round(o.width_cm, 1), "depth_valid": o.depth_valid,
        "segmentation_id": o.segmentation_id, "confidence": round(o.confidence, 2)} for o in observation.objects]
    camera = {"frame_id": frame.frame_id, "captured_at": frame.captured_at,
        "width_px": frame.camera.width, "height_px": frame.camera.height,
        "depth_units": "metres camera-space Z", "segmentation_ids": "PyBullet body IDs; -1 background",
        "eye_m": frame.camera.eye_m, "target_m": frame.camera.target_m,
        "near_m": frame.camera.near_m, "far_m": frame.camera.far_m}
    summary = {"task": task, "camera": camera, "objects_from_rgbd_segmentation": details,
        "action_limits": {"x_cm": [0, 60], "y_cm": [0, 60], "z_cm": [0, 30]}}
    prompt = (
        "Choose exactly one next action for the simulated Franka Panda using the current camera image and sensor summary. "
        "Return JSON only: {\"done\":true} or {\"kind\":\"move\",\"x_cm\":number,\"y_cm\":number,\"z_cm\":number} "
        "or {\"kind\":\"gripper\",\"state\":\"open\"|\"closed\"}. Use only the observed object and task. "
        "Do not invent object coordinates: use metric estimates from the sensor summary. Keep all moves inside stated bounds. "
        "After the object is placed at the requested destination and confirmed by the latest image, return done."
    )
    b64 = base64.b64encode(_png_bytes(frame.rgb)).decode("ascii")
    payload = {"model": MODEL, "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": [{"type": "text", "text": json.dumps(summary)},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]},
    ], "response_format": {"type": "json_object"}}
    request = urllib.request.Request(BASE_URL.rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "roboarm-demo/1.0", "x-opencode-session": _SESSION_ID})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"OpenCode Go rejected the vision turn (HTTP {exc.code}); verify {MODEL} image input support") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"OpenCode vision action request failed: {exc}") from exc
    try:
        result = json.loads(body["choices"][0]["message"]["content"])
        if result.get("done") is True:
            return None
        kind = result["kind"]
        if kind == "move":
            x, y, z = (float(result[k]) for k in ("x_cm", "y_cm", "z_cm"))
            if not (0 <= x <= 60 and 0 <= y <= 60 and 0 <= z <= 30):
                raise ValueError("model action is outside the simulation workspace")
            return Action("move", x, y, z)
        if kind == "gripper" and result["state"] in ("open", "closed"):
            return Action("gripper", state=result["state"])
        raise ValueError("unsupported action")
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise RuntimeError(f"model returned an invalid action: {exc}") from exc
