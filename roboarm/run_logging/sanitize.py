"""Secret redaction for run artifacts (domain-independent).

Mapping keys are matched after normalization (lowercase, ``-``/``.`` ->
``_``): any key containing a credential substring (``api_key``, ``token``,
``secret``, ``auth``, ``session``, ``cookie``, ``password``, ``credential``,
...) or exactly ``headers`` has its value replaced. Numeric token-count
fields (``total_tokens`` etc.) and the narrative key ``author`` are kept.
String values additionally have environment credential values, bearer
tokens, ``sk-...`` tokens, and credential URL query parameters scrubbed.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np

_API_KEY_ENV_FALLBACK = "OPENAI_API_KEY"
_SECRET_ENV_NAMES = (_API_KEY_ENV_FALLBACK, "OPENCODE_SESSION_ID")
_SECRET_ENV_HINTS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "AUTHORIZATION")
_REDACTED = "[REDACTED]"

_KEY_SUBSTRINGS = (
    "api_key", "apikey", "token", "secret", "auth", "session", "cookie",
    "password", "credential", "passwd", "private_key", "accesskey",
    "access_key", "signature",
)
_EXACT_SECRET_KEYS = {"headers", "key"}
# Narrative/benign keys that contain a substring spuriously.
_BENIGN_KEYS = {"author", "authors", "authority"}
# Numeric usage counts are not credentials.
_TOKEN_COUNT_SUFFIX = "_tokens"
_TOKEN_COUNT_KEYS = {"tokens", "token_count", "max_tokens"}

_BEARER_RE = re.compile(r"(?i)\bBearer\s+\S+")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
# Bare "token <value>" in free text (e.g. exception messages). Bounded to
# credential-shaped values (contains a digit, '-'/'_'/'.', or is long) so
# narrative like "token count is 3" survives.
_TOKEN_VALUE_RE = re.compile(r"(?i)\b(token)(\s+)(\S+)")
_URL_PARAM_RE = re.compile(r"([?&])([A-Za-z0-9_.\-~]+)=([^&\s\"'<>]+)")


def _secret_values() -> list[str]:
    values: set[str] = set()
    for name, value in os.environ.items():
        upper = name.upper()
        if value and len(value) >= 4 and (
            name in _SECRET_ENV_NAMES or any(hint in upper for hint in _SECRET_ENV_HINTS)
        ):
            values.add(value)
    return sorted(values, key=len, reverse=True)


def _normalize_key(key: Any) -> str:
    return re.sub(r"[-.]", "_", str(key).lower())


def _key_is_secret(key: Any) -> bool:
    normalized = _normalize_key(key)
    if normalized in _BENIGN_KEYS:
        return False
    if normalized in _EXACT_SECRET_KEYS:
        return True
    return any(sub in normalized for sub in _KEY_SUBSTRINGS)


def _is_token_count_key(normalized: str, value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    return normalized in _TOKEN_COUNT_KEYS or normalized.endswith(_TOKEN_COUNT_SUFFIX)


def _redact_url_params(text: str) -> str:
    def replace(match: re.Match) -> str:
        param = match.group(2)
        if _key_is_secret(param):
            return f"{match.group(1)}{param}={_REDACTED}"
        return match.group(0)
    return _URL_PARAM_RE.sub(replace, text)


def _redact_bare_token(match: re.Match) -> str:
    value = match.group(3)
    if any(ch.isdigit() for ch in value) or any(c in value for c in "-_.") or len(value) >= 12:
        return f"{match.group(1)}{match.group(2)}{_REDACTED}"
    return match.group(0)


def redact_text(text: str) -> str:
    for secret in _secret_values():
        text = text.replace(secret, _REDACTED)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    text = _SK_RE.sub(_REDACTED, text)
    text = _TOKEN_VALUE_RE.sub(_redact_bare_token, text)
    return _redact_url_params(text)


def sanitize(value: Any) -> Any:
    """Return a JSON-safe copy with credential material redacted."""
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            key_text = redact_text(str(key))
            normalized = _normalize_key(key)
            # Absence is not a secret: a None token-count field (never-seen
            # usage total) stays None instead of becoming "[REDACTED]".
            is_token_count = (
                normalized in _TOKEN_COUNT_KEYS or normalized.endswith(_TOKEN_COUNT_SUFFIX))
            if is_token_count and item is None:
                cleaned[key_text] = None
            elif _key_is_secret(key) and not _is_token_count_key(normalized, item):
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
        return redact_text(str(value))
    if isinstance(value, str):
        return redact_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if hasattr(value, "__dict__"):
        return sanitize(vars(value))
    return redact_text(str(value))


def json_default(value: Any) -> Any:
    """``json.dumps`` fallback for values sanitize() may have passed through."""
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
