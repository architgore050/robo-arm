"""Small helpers shared by RoboArm-translated benchmark probes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Mapping


def write_golden_sidecars(report: Any, golden_for_episode: Callable[[Any], Mapping[str, Any]]) -> None:
    """Persist each translated case's expected RoboArm outcome beside artifacts."""
    for episode in report.episodes:
        golden = dict(golden_for_episode(episode))
        Path(episode.artifact_dir, "golden.json").write_text(
            json.dumps(golden, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
