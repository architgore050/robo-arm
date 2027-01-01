"""Secret redaction for run artifacts (domain-independent).

Mapping keys are matched after normalization (lowercase, ``-``/``.`` ->
``_``): any key containing a credential substring (``api_key``, ``token``,
``secret``, ``auth``, ``session``, ``cookie``, ``password``, ``credential``,
...) or exactly ``headers`` has its value replaced. Numeric token-count
fields (``total_tokens`` etc.) and the narrative key ``author`` are kept.
String values additionally have environment credential values, bearer
tokens, ``sk-...`` tokens, and credential URL query parameters scrubbed.
Free text likewise has credential ``key[:=]value`` assignments (including
JSON-in-string and header forms), ``Authorization`` scheme/raw values, and
credential URL userinfo passwords, ``sig`` parameters, and credential
path segments scrubbed.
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
_SECRET_ENV_HINTS = (
    "API_KEY", "SECRET", "TOKEN", "PASSWORD", "AUTHORIZATION",
    "SESSION", "CREDENTIAL", "PRIVATE",
)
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
_NUMERIC_VALUE_RE = re.compile(r"-?\d+(\.\d+)?")
# Free-text credential assignment: bare key=value, header key: value, and
# JSON-in-string pairs. The key is gated by _key_is_secret in the callback,
# so the vocabulary lives in exactly one place. Unquoted values stop at
# whitespace and JSON/URL/sentence delimiters (notably `[`, so an existing
# [REDACTED] never re-matches).
_CREDENTIAL_ASSIGNMENT_RE = re.compile(
    r"(?P<prefix>\\?[\"']?\s*)"
    r"(?P<key>[A-Za-z][A-Za-z0-9_.\-~]*)"
    r"(?P<kquote>\\?[\"']?)"
    r"(?P<sep>\s*[:=]\s*)"
    r"(?:\"(?P<vq>[^\"]*)\"|'(?P<vs>[^']*)'|(?P<vu>[^\s\"',;&<>\[\]\)}]+))"
)
_AUTHORIZATION_RE = re.compile(
    r"(?i)\b(authorization)(\s*[:=]\s*)"
    r"(?:([A-Za-z][A-Za-z0-9_-]*)\s+)?([^\s,;\"'<>\[\]\)}]+)"
)
_URL_USERINFO_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.\-]*://[^\s/:@\"'<>]+:)([^\s/@\"'<>]+)(@)"
)
_CREDENTIAL_PATH_RE = re.compile(
    r"(?i)/(api[-_]?key|credentials|credential|signature|token|secret|"
    r"session|password|passwd|sig|reset)/([^\s/\"'<>?#\[\]\)},;]+)"
)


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
    # `sig` as a whole key component only: substring matching would falsely
    # redact design/assign/signal_strength.
    if normalized == "sig" or normalized.startswith("sig_") or normalized.endswith("_sig"):
        return True
    if normalized in _EXACT_SECRET_KEYS:
        return True
    return any(sub in normalized for sub in _KEY_SUBSTRINGS)


def _is_token_count_name(normalized: str) -> bool:
    return normalized in _TOKEN_COUNT_KEYS or normalized.endswith(_TOKEN_COUNT_SUFFIX)


def _is_token_count_key(normalized: str, value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    return _is_token_count_name(normalized)


def _is_credential_shaped(value: str) -> bool:
    # Bound for unquoted-colon assignments and single-token Authorization
    # values, so narrative like "token: expected ..." survives. (The bare
    # "token <value>" rule above keeps its own looser bound, as before.)
    if len(value) >= 12:
        return True
    return len(value) >= 8 and (
        any(ch.isdigit() for ch in value) or any(c in value for c in "-_./+=")
    )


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


def _credential_assignment_replacement(match: re.Match) -> str | None:
    key = match.group("key")
    normalized = _normalize_key(key)
    if not _key_is_secret(key):
        return None
    if match.group("vq") is not None:
        value, quote, quoted = match.group("vq"), '"', True
    elif match.group("vs") is not None:
        value, quote, quoted = match.group("vs"), "'", True
    else:
        value, quote, quoted = match.group("vu"), "", False
    if not value:
        return None
    # Numeric token counts in stringified usage stay, mirroring the
    # structured path; bare token=42 / password=1234 are not carved out.
    if _is_token_count_name(normalized) and _NUMERIC_VALUE_RE.fullmatch(value):
        return None
    # Unquoted Authorization assignments are left to the Authorization
    # rule below so a scheme+payload pair is consumed together
    # (Authorization=Basic <v> must not strand the payload).
    if normalized == "authorization" and not quoted:
        return None
    sep = match.group("sep")
    # Strong anchors (`=` separator, quoted value) redact any non-empty
    # value; an unquoted colon needs a hyphenated header name or a
    # credential-shaped value.
    if "=" not in sep and not quoted and "-" not in key \
            and not _is_credential_shaped(value):
        return None
    return (
        f"{match.group('prefix')}{key}{match.group('kquote')}{sep}"
        f"{quote}{_REDACTED}{quote}"
    )


def _redact_credential_assignments(text: str) -> str:
    parts: list[str] = []
    copied_until = 0
    cursor = 0
    while True:
        match = _CREDENTIAL_ASSIGNMENT_RE.search(text, cursor)
        if match is None:
            break
        replacement = _credential_assignment_replacement(match)
        if replacement is None:
            # Do not consume a preserved match: an assignment nested in
            # its value ({"note": "api_key=..."}) must still be found.
            # Resume after the key so suffixes of a benign key (author in
            # "author=Ada") are not re-matched as secret keys.
            cursor = match.end("key")
            continue
        parts.append(text[copied_until:match.start()])
        parts.append(replacement)
        copied_until = match.end()
        cursor = match.end()
    parts.append(text[copied_until:])
    return "".join(parts)


def _redact_authorization(match: re.Match) -> str:
    _word, sep, scheme, value = match.groups()
    if scheme is not None:
        return f"{match.group(1)}{sep}{scheme} {_REDACTED}"
    if "=" in sep or _is_credential_shaped(value):
        return f"{match.group(1)}{sep}{_REDACTED}"
    return match.group(0)


def _redact_url_userinfo(match: re.Match) -> str:
    return f"{match.group(1)}{_REDACTED}{match.group(3)}"


def _redact_credential_path(match: re.Match) -> str:
    return f"/{match.group(1)}/{_REDACTED}"


def redact_text(text: str) -> str:
    for secret in _secret_values():
        text = text.replace(secret, _REDACTED)
    text = _URL_USERINFO_RE.sub(_redact_url_userinfo, text)
    text = _redact_credential_assignments(text)
    text = _AUTHORIZATION_RE.sub(_redact_authorization, text)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    text = _SK_RE.sub(_REDACTED, text)
    text = _TOKEN_VALUE_RE.sub(_redact_bare_token, text)
    text = _redact_url_params(text)
    return _CREDENTIAL_PATH_RE.sub(_redact_credential_path, text)


def sanitize(value: Any) -> Any:
    """Return a JSON-safe copy with credential material redacted."""
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            key_text = redact_text(str(key))
            normalized = _normalize_key(key)
            # Absence is not a secret: a None token-count field (never-seen
            # usage total) stays None instead of becoming "[REDACTED]".
            is_token_count = _is_token_count_name(normalized)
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
