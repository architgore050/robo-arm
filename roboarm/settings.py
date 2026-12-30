import os
from pathlib import Path

# Keep the existing OpenCode Go model, endpoint, and credential source.
MODEL = "muse-ember-1.1"
BASE_URL = "https://opencode.ai/inference/go/openai/v1"
API_KEY_ENV = "OPENAI_API_KEY"
# OpenCode's model catalog lists image input for muse-ember-1.1. Keep modality
# metadata alongside the pinned model so model changes fail clearly until checked.
MODEL_INPUT_MODALITIES = frozenset({"text", "image"})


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

