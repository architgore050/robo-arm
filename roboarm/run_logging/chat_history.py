"""Exact chat-history artifacts for run artifacts (domain-independent).

Builds, from a plain request-trace dict supplied by the caller, the
per-call chat record a reviewing agent needs offline: the exact system
prompt and user text as sent, image parts as hash references (never
base64) linked to the saved per-turn PNGs, the structured history array,
the full provider response message object verbatim (all fields, including
``reasoning_content``/``tool_calls`` when present), and parsed actions.
Thinking fields are never fabricated: absence is recorded as
``reasoning_present: false``.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping

from .sanitize import sanitize

REASONING_KEYS = ("reasoning_content", "reasoning", "thinking", "reasoning_details")


def reasoning_present(message: Any) -> bool:
    if not isinstance(message, Mapping):
        return False
    return any(
        key in message and message[key] not in (None, "", [], {})
        for key in REASONING_KEYS
    )


def _sensor_summary(trace: Mapping[str, Any]) -> Mapping[str, Any]:
    summary = trace.get("sensor_summary")
    return summary if isinstance(summary, Mapping) else {}


def _recent_turns(trace: Mapping[str, Any], chat_request: Mapping[str, Any]) -> list:
    for source in (trace, chat_request, _sensor_summary(trace)):
        value = source.get("recent_turns") if isinstance(source, Mapping) else None
        if isinstance(value, (list, tuple)):
            return list(value)
    return []


def _object_ids(trace: Mapping[str, Any]) -> list:
    objects = _sensor_summary(trace).get("objects_from_rgbd_segmentation")
    if not isinstance(objects, (list, tuple)):
        return []
    return [o.get("id") for o in objects if isinstance(o, Mapping) and o.get("id") is not None]


def _enrich_image_parts(messages: list, image_refs: list[Mapping[str, Any]]) -> None:
    """Link image message parts to saved PNG refs by sha256, falling back to order."""
    by_sha = {ref.get("sha256"): ref for ref in image_refs if ref.get("sha256")}
    image_index = 0
    for message in messages:
        if not isinstance(message, Mapping) or message.get("role") != "user":
            continue
        content = message.get("content")
        if not isinstance(content, (list, tuple)):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") not in ("image_url", "image"):
                continue
            ref = by_sha.get(part.get("png_sha256"))
            if ref is None and image_index < len(image_refs):
                ref = image_refs[image_index]
            image_index += 1
            if ref is not None:
                part["saved_path"] = ref.get("path")
                part["view"] = ref.get("view")
                if part.get("width_px") is None:
                    part["width_px"] = ref.get("width_px")
                if part.get("height_px") is None:
                    part["height_px"] = ref.get("height_px")
                if part.get("png_sha256") is None:
                    part["png_sha256"] = ref.get("sha256")
                if part.get("png_byte_length") is None:
                    part["png_byte_length"] = ref.get("png_byte_length")


def build_chat_artifact(trace: Mapping[str, Any], *, turn: int | None, call_id: str,
                        image_refs: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Assemble one call's chat record from a trace dict (sanitized on return)."""
    trace = dict(trace) if isinstance(trace, Mapping) else {}
    chat_request = trace.get("chat_request") if isinstance(trace.get("chat_request"), Mapping) else {}

    messages = chat_request.get("messages")
    if isinstance(messages, (list, tuple)) and messages:
        messages = copy.deepcopy(list(messages))
    else:
        # Legacy/synthesized traces: rebuild from the captured text fields.
        user_text = trace.get("user_text")
        if user_text is None and trace.get("sensor_summary") is not None:
            import json as _json
            user_text = _json.dumps(trace["sensor_summary"])
        messages = [
            {"role": "system", "content": trace.get("system_prompt")},
            {"role": "user", "content": [{"type": "text", "text": user_text}]},
        ]
    _enrich_image_parts(messages, list(image_refs or []))

    response_message = trace.get("response_message")
    response_source = "response_message" if isinstance(response_message, Mapping) else None
    if response_message is None and trace.get("raw_response") is not None:
        response_message = {"content": trace.get("raw_response")}
        response_source = "raw_response_fallback"
    has_reasoning = bool(
        trace.get("reasoning_present") if trace.get("reasoning_present") is not None else False
    ) or reasoning_present(response_message)

    artifact: dict[str, Any] = {
        "turn": turn,
        "call_id": call_id,
        "frame_id": trace.get("frame_id"),
        "model": trace.get("model"),
        "prompt_version": trace.get("prompt_version"),
        "structured_output": trace.get("structured_output"),
        "input_mode": trace.get("input_mode"),
        "view_count": trace.get("view_count"),
        "request_messages": messages,
        "recent_turns": _recent_turns(trace, chat_request),
        "sensor_summary": sanitize(_sensor_summary(trace)) if _sensor_summary(trace) else None,
        "perceived_object_ids": _object_ids(trace),
        "image_order": list(chat_request.get("image_order") or _sensor_summary(trace).get("image_order") or []),
        "response_message": response_message,
        "response_message_source": response_source,
        "response_content": trace.get("raw_response"),
        "reasoning_present": has_reasoning,
        "finish_reason": trace.get("response_finish_reason", trace.get("finish_reason")),
        "response_id": trace.get("response_id"),
        "usage": trace.get("usage"),
        "parsed_actions": trace.get("parsed_actions"),
        "parsed_action": trace.get("parsed_action"),
        "status_code": trace.get("status_code"),
        "attempts": trace.get("attempts"),
        "retry_count": trace.get("retry_count"),
        "attempt_errors": trace.get("attempt_errors"),
        "attempt_records": trace.get("attempt_records"),
        "latency_seconds": trace.get("latency_seconds"),
        "error": trace.get("error"),
    }
    return sanitize(artifact)
