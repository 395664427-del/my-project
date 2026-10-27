"""NFR-002：感知代码/产物不得出现明文凭证。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from panoptes.models.scene import CameraMode, SceneType
from panoptes.perception.types import CalibrationProfile, PerceptionRecord

REPO = Path(__file__).resolve().parents[2]
SCAN_PATHS = [
    REPO / "src" / "panoptes" / "perception",
    REPO / "src" / "panoptes" / "pipeline" / "perception_artifact.py",
    REPO / "src" / "panoptes" / "pipeline" / "adjudicate.py",
    REPO / "src" / "panoptes" / "eval",
]
PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{12,}"),
    re.compile(r"api[_-]?key\s*[=:]\s*['\"][^'\"]{8,}", re.I),
    re.compile(r"Authorization\s*[:=]\s*['\"]Bearer\s+[A-Za-z0-9._-]{8,}", re.I),
]


def test_no_literal_credentials_in_perception_code():
    hits: list[str] = []
    for root in SCAN_PATHS:
        files = [root] if root.is_file() else list(root.rglob("*.py"))
        for path in files:
            text = path.read_text(encoding="utf-8")
            for pattern in PATTERNS:
                if pattern.search(text):
                    hits.append(f"{path.relative_to(REPO)}: {pattern.pattern}")
    assert hits == []


def test_perception_record_contains_no_credentials_or_absolute_paths():
    record = PerceptionRecord(
        run_id="run_001",
        video_id="video_001",
        generated_at="2026-10-21T00:00:00+00:00",
        scene={
            "route_id": "fixed_intersection",
            "camera_mode": CameraMode.FIXED,
            "scene_type": SceneType.INTERSECTION,
            "width": 1280,
            "height": 720,
        },
        calibration=CalibrationProfile(method="none", metric_valid=False),
        model_refs=[
            {
                "model_id": "road_user_dfine_s",
                "version": "1.0.0",
                "sha256": "0" * 64,
                "license": "Apache-2.0",
                "status": "available",
            }
        ],
    )
    payload = json.dumps(record.model_dump(mode="json", by_alias=True))
    assert "sk-" not in payload
    assert "Bearer" not in payload
    assert "/Users/" not in payload
    assert "base_url" not in payload
