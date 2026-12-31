"""OpenCode Go catalog discovery for live RoboArm evaluation.

The catalog is fetched without authentication because the public endpoint lists
public model metadata. Model calls still use the locally configured Go key.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import urllib.request


CATALOG_URL = "https://opencode.ai/inference/go/v1/models"


@dataclass(frozen=True)
class ModelCandidate:
    model_id: str
    name: str
    input_modalities: tuple[str, ...]
    structured_output: bool
    input_price: float
    output_price: float

    @property
    def supports_image(self) -> bool:
        return any(item == "image" or item.startswith("image/") for item in self.input_modalities)


def parse_catalog(payload: dict) -> tuple[ModelCandidate, ...]:
    candidates = []
    for item in payload.get("data", ()):
        if item.get("type") != "chat":
            continue
        if str(item.get("status", "")).lower() in {"deprecated", "retired", "disabled"}:
            continue
        cost = item.get("cost", {}).get("text", {})
        input_price = cost.get("input", {}).get("price")
        output_price = cost.get("output", {}).get("price")
        modalities = tuple(item.get("modalities", {}).get("input", ()))
        if input_price != 0 or output_price != 0 or "text" not in modalities:
            continue
        candidates.append(ModelCandidate(
            model_id=item["id"],
            name=item.get("name", item["id"]),
            input_modalities=modalities,
            structured_output=bool(item.get("capabilities", {}).get("structured_output", False)),
            input_price=float(input_price),
            output_price=float(output_price),
        ))
    return tuple(sorted(candidates, key=lambda candidate: candidate.model_id))


def discover_free_models(*, timeout_seconds: float = 15.0) -> tuple[ModelCandidate, ...]:
    request = urllib.request.Request(CATALOG_URL, headers={"User-Agent": "roboarm-eval/1.0"})
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        return parse_catalog(json.loads(response.read()))
