"""Field provenance tags for run artifacts (XR-Harness, report delta #1).

Every tagged container (an ``events.jsonl`` line, a chat artifact, a
``diagnostic_ground_truth`` payload, ``summary.json``) carries ONE
consistent schema, additive to the pre-existing fields::

    "provenance": {"<dotted field path>": "<tag>", ...},
    "provenance_schema_version": 1

Paths use ``[]`` for list elements (``objects[].height_cm``). Only
fields actually present in the container are tagged, and only the
field classes below; unlisted metadata (turns, counts, timings, usage)
stays untagged rather than guessing a class for it. Artifacts written
before this schema simply lack both keys and remain readable untagged.

Tags:

- ``measured``: read back from simulator physics / sensor capture by
  the harness -- the ``diagnostic_ground_truth`` payload (wholesale:
  every section is physics truth at capture, including the arithmetic
  clearance fields derived from measured AABBs, never from perception),
  camera poses/config, saved image/sensor refs, sim execution outcomes
  (``accepted``/``detail``), and oracle verification verdicts.
- ``commanded``: issued as a command -- the ``action`` object on
  action_result/rejection/verification events and ``parsed_actions`` /
  ``parsed_action`` on model_request events and chat artifacts
  (model-origin; on harness-synthesized traces, the harness-issued
  action recorded in place of a model response).
- ``inferred``: estimated by perception from RGB-D segmentation, or
  computed by the harness from inferred inputs -- perceived object
  ``x_cm``/``y_cm``/``workspace_cm``/``height_cm``/``width_cm``/
  ``median_surface*_cm``/``confidence``/``depth_valid_fraction``, and
  the derived ``grasp_z_cm`` (computed from the inferred ``height_cm``).
  Source locators already recorded alongside them (``source_frame``,
  ``visible_px``) are not tagged: they describe where the estimate
  came from, they are not the estimate.

Estimate-as-fact detection (``estimate_as_fact`` warning events)
-----------------------------------------------------------------
An event fires ONLY when an inferred or commanded value is presented
in a position that reads as verified fact, in exactly two narrow
checks (kept narrow to avoid log spam; anything else -- notably the
legitimate use of inferred ``grasp_z_cm`` as a descend target -- is
tagged ``inferred`` and NOT flagged):

1. ``done_claim_contradicted``: a ``done`` action (a commanded claim
   that the requested object is visibly released at the claimed goal)
   is contradicted by fresh measurement -- either the oracle
   verification verdict is ``success=False`` (``log_verification``),
   or the claim is rejected before verification (``log_rejection``,
   e.g. claimed goal/object disagrees with the task oracle). At most
   one event per turn: a verification failure is followed by a
   rejection for the same claim, and the second sighting is deduped.
   This is the XR-Harness outcome-hallucination shape: stated belief
   contradicting measured state.
2. ``unattributed_estimate``: a recorded perceived object presents
   ``height_cm`` and/or ``width_cm`` while carrying NEITHER
   ``confidence`` NOR any source locator (``source_frame`` /
   ``detector`` / ``source``). The normal perception payload and the
   intent sensor summary carry both, so they never fire; only a
   summary that strips the attribution does. One event per offending
   object per log call.

Out of scope (documented residual): the scripted baseline in
``roboarm/evaluation.py`` is not run-logged (no run directory), so its
``z = max(5.0, height_cm)`` place descent produces no event here; its
actions are already tagged ``commanded``-shaped in parity traces by
virtue of being issued actions, and its grasp descent uses the same
computed ``grasp_z_for_height`` tagged ``inferred`` above.
"""
from __future__ import annotations

import numbers
from typing import Any, Mapping

MEASURED = "measured"
COMMANDED = "commanded"
INFERRED = "inferred"

PROVENANCE_SCHEMA_VERSION = 1

PROVENANCE_LEGEND = (
    "Provenance (`provenance` mapping, schema "
    f"{PROVENANCE_SCHEMA_VERSION}): `measured` = simulator physics/sensor "
    "truth read by the harness, `commanded` = model-issued action, "
    "`inferred` = perception estimate or value computed from inferred "
    "inputs (e.g. `grasp_z_cm` from `height_cm`) -- never read "
    "`inferred` as verified fact; `estimate_as_fact` events flag a "
    "commanded/inferred value presented as fact (contradicted `done` "
    "claim, or height/width recorded without confidence/source)."
)

# Perceived-object fields that are estimates (see module docstring).
# ``median_surface_cm`` is the intent-summary spelling;
# ``median_surface_height_cm`` is the perception-dataclass spelling.
_PERCEIVED_FIELDS = (
    "x_cm", "y_cm", "workspace_cm", "height_cm", "width_cm", "grasp_z_cm",
    "median_surface_height_cm", "median_surface_cm", "confidence",
    "depth_valid_fraction",
)
# Source locators that attribute a perceived estimate to its detector.
_SOURCE_LOCATORS = ("source_frame", "detector", "source")


def _is_number(value: Any) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def _field(value: Any, name: str) -> Any:
    """Field of a mapping/dataclass/namespace payload, else ``None``."""
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _tag_perceived_objects(
    tags: dict[str, str], objects: Any, prefix: str,
) -> None:
    """Tag perceived-estimate fields present in any object payload."""
    if not isinstance(objects, (list, tuple)):
        return
    present: set[str] = set()
    for obj in objects:
        if isinstance(obj, Mapping):
            present.update(f for f in _PERCEIVED_FIELDS if f in obj)
    for field in _PERCEIVED_FIELDS:
        if field in present:
            tags[f"{prefix}.{field}"] = INFERRED


def provenance_for_event(
    kind: str, payload: Mapping[str, Any] | None, *, has_diagnostic: bool = False,
) -> dict[str, str]:
    """Provenance mapping (dotted path -> tag) for one event payload.

    Pure and shape-tolerant: unknown kinds and missing fields simply
    yield fewer (or no) tags. ``has_diagnostic`` tags the whole
    ``diagnostic_ground_truth`` section ``measured`` (its own nested
    ``provenance`` mapping, stamped by ``label_diagnostic``, tags each
    GT section individually).
    """
    payload = payload if isinstance(payload, Mapping) else {}
    tags: dict[str, str] = {}
    if kind == "observation":
        _tag_perceived_objects(tags, payload.get("objects"), "objects[]")
        for field in ("camera", "auxiliary_cameras", "images"):
            if field in payload:
                tags[field] = MEASURED
    elif kind == "model_request":
        summary = payload.get("sensor_summary")
        if isinstance(summary, Mapping):
            _tag_perceived_objects(
                tags, summary.get("objects_from_rgbd_segmentation"),
                "sensor_summary.objects_from_rgbd_segmentation[]")
        for field in ("parsed_actions", "parsed_action"):
            if payload.get(field) is not None:
                tags[field] = COMMANDED
    elif kind == "action_result":
        if payload.get("action") is not None:
            tags["action"] = COMMANDED
        for field in ("accepted", "detail", "simulation_s"):
            if field in payload:
                tags[field] = MEASURED
    elif kind == "rejection":
        if payload.get("action") is not None:
            tags["action"] = COMMANDED
    elif kind == "verification":
        if payload.get("action") is not None:
            tags["action"] = COMMANDED
        for field in ("verification", "success", "distance_cm", "detail"):
            if field in payload:
                tags[field] = MEASURED
    elif kind == "action_image":
        if "images" in payload:
            tags["images"] = MEASURED
    elif kind == "episode_end":
        for field in ("verification", "final_distance_cm"):
            if field in payload:
                tags[field] = MEASURED
    elif kind == "estimate_as_fact":
        if payload.get("check") == "done_claim_contradicted":
            for field in ("claimed_object_id", "claimed_goal_xy_cm"):
                if field in payload:
                    tags[field] = COMMANDED
            for field in ("verification_success", "verification_detail",
                          "verification_distance_cm"):
                if field in payload:
                    tags[field] = MEASURED
        elif payload.get("check") == "unattributed_estimate":
            if "fields" in payload:
                tags["fields"] = INFERRED
    if has_diagnostic:
        tags["diagnostic_ground_truth"] = MEASURED
    return tags


def provenance_for_chat(artifact: Mapping[str, Any] | None) -> dict[str, str]:
    """Provenance mapping for a chat artifact.

    Chat artifacts carry the same ``sensor_summary`` / ``parsed_actions``
    keys as model_request events, so the event mapping is reused.
    """
    return provenance_for_event("model_request", artifact)


def diagnostic_provenance(payload: Mapping[str, Any]) -> dict[str, str]:
    """Per-section tags for a diagnostic payload: wholesale ``measured``."""
    return {
        key: MEASURED for key in payload
        if key not in ("not_model_visible", "provenance",
                       "provenance_schema_version")
    }


def unattributed_estimate_warnings(
    objects: Any, *, context: str,
) -> list[dict[str, Any]]:
    """Warnings for objects presenting height/width with no attribution.

    Fires per object only when ``height_cm``/``width_cm`` is numeric
    AND both ``confidence`` and every source locator are absent
    (``None`` counts as absent). See module docstring, check 2.
    """
    warnings: list[dict[str, Any]] = []
    if not isinstance(objects, (list, tuple)):
        return warnings
    for index, obj in enumerate(objects):
        if not isinstance(obj, Mapping):
            continue
        presented = [f for f in ("height_cm", "width_cm") if _is_number(obj.get(f))]
        if not presented:
            continue
        missing: list[str] = []
        if obj.get("confidence") is None:
            missing.append("confidence")
        if all(obj.get(name) is None for name in _SOURCE_LOCATORS):
            missing.append("source_frame/detector/source")
        if len(missing) < 2:
            continue
        warning: dict[str, Any] = {
            "check": "unattributed_estimate",
            "context": context,
            "object_index": index,
            "fields": presented,
            "missing": missing,
            "detail": (
                f"{context}[{index}] presents {', '.join(presented)} "
                "(inferred) without confidence or source_frame/detector"),
        }
        object_id = obj.get("object_id", obj.get("id"))
        if object_id is not None:
            warning["object_id"] = object_id
        warnings.append(warning)
    return warnings


def done_claim_contradiction(
    action: Any, *, verification_success: Any = None,
    verification_detail: Any = None, verification_distance_cm: Any = None,
    reason: Any = None,
) -> dict[str, Any] | None:
    """Warning payload when a ``done`` claim contradicts measurement.

    ``None`` for non-``done`` actions, and ``None`` when the claim is
    confirmed (``verification_success`` truthy) or no contradicting
    evidence was supplied at all. See module docstring, check 1.
    """
    if _field(action, "kind") != "done":
        return None
    if verification_success is not None and bool(verification_success):
        return None
    if verification_success is None and reason is None:
        return None
    warning: dict[str, Any] = {
        "check": "done_claim_contradicted",
        "detail": (
            "done claim (commanded) contradicted by measured state: "
            + str(verification_detail or reason)),
    }
    object_id = _field(action, "object_id")
    if object_id is not None:
        warning["claimed_object_id"] = object_id
    goal = _field(action, "goal_xy_cm")
    if goal is not None:
        warning["claimed_goal_xy_cm"] = goal
    if verification_success is not None:
        warning["verification_success"] = bool(verification_success)
    if verification_detail is not None:
        warning["verification_detail"] = verification_detail
    if verification_distance_cm is not None:
        warning["verification_distance_cm"] = verification_distance_cm
    if reason is not None:
        warning["reason"] = reason
    return warning
