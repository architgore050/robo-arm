"""Diagnostic payload labelling for run artifacts.

The logging infra is domain-independent: callers (the harness, which owns
the simulator) capture ground-truth payloads as plain dicts and pass them
in. This module only sanitizes them and stamps the offline-only label; it
never queries a simulator and never feeds anything back to a model.
"""
from __future__ import annotations

from typing import Any, Mapping

from .sanitize import sanitize


def label_diagnostic(payload: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Sanitize a diagnostic payload and mark it ``not_model_visible``."""
    if payload is None:
        return None
    clean = sanitize(dict(payload))
    if isinstance(clean, dict):
        clean["not_model_visible"] = True
    return clean
