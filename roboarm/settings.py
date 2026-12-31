import os
from pathlib import Path

# Central model/provider policy for the CLI and every benchmark runner.
MODEL = "muse-ember-1.1"
MODEL_NAME = "Muse Ember 1.1"
BASE_URL = "https://opencode.ai/inference/go/openai/v1"
API_KEY_ENV = "OPENAI_API_KEY"
# VLA evaluation requires image input. The selected default is image-capable.
MODEL_INPUT_MODALITIES = frozenset({"text", "image"})
MODEL_STRUCTURED_OUTPUT = True
MODEL_INPUT_PRICE = 0.07
MODEL_OUTPUT_PRICE = 0.35
REQUIRE_IMAGE_INPUT = True


def supports_image(model_id: str, modalities=None) -> bool:
    """Resolve image support from supplied catalog metadata or default settings."""
    declared = MODEL_INPUT_MODALITIES if model_id == MODEL else modalities
    if not declared:
        return False
    return any(item == "image" or str(item).startswith("image/") for item in declared)


def load_local_env(path: str | Path = ".env") -> None:
    """Load simple KEY=VALUE entries without overriding the shell environment."""
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))

