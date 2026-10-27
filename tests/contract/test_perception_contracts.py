"""008 感知契约测试（零 token、不依赖模型权重）。

验证的是**形状与诚实降级规则**：
- 四个 JSON Schema 本身合法；
- `SceneProfile` 未知相机模式必须带降级原因；
- `MeasurementEvidence` 的 validity 条件；
- 模型清单的许可白名单；
- 评测清单 ≥60 段、硬负样本 ≥50%。
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
import yaml

from panoptes.models.scene import CameraMode, SceneProfile, SceneType
from panoptes.perception.manifest import license_allowed
from panoptes.perception.types import (
    CalibrationProfile,
    MeasurementEvidence,
    ModelEntry,
    ModelManifest,
    ModelStatus,
    PerceptionRecord,
)

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs" / "008-traffic-accident-quality" / "contracts"


def _schema(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "name",
    [
        "scene-profile.schema.json",
        "perception-evidence.schema.json",
        "model-manifest.schema.json",
        "benchmark-manifest.schema.json",
    ],
)
def test_schema_is_valid_draft2020(name: str):
    jsonschema.Draft202012Validator.check_schema(_schema(name))


def test_scene_profile_unknown_requires_reason():
    profile = SceneProfile(
        route_id="auto_unknown",
        camera_mode=CameraMode.UNKNOWN,
        scene_type=SceneType.UNKNOWN,
        width=1280,
        height=720,
        degraded=True,
        notes=["样本不足，无法判定相机模式"],
    )
    assert profile.degraded is True
    with pytest.raises(ValueError):
        SceneProfile(
            route_id="auto_unknown",
            camera_mode=CameraMode.UNKNOWN,
            scene_type=SceneType.UNKNOWN,
            width=1280,
            height=720,
        )


def test_measurement_invalid_requires_reason():
    with pytest.raises(ValueError):
        MeasurementEvidence(
            pair_track_ids=[1, 2],
            method="pixel_scan",
            validity="invalid",
            invalid_reason=None,
        )


def test_measurement_valid_requires_identity_and_coverage():
    with pytest.raises(ValueError):
        MeasurementEvidence(
            pair_track_ids=[1, 2],
            method="pixel_scan",
            gap_series_px=[10.0, 0.0],
            identity_distinct=False,
            track_coverage=0.9,
            validity="valid",
        )


def test_metric_valid_requires_metric_gap():
    with pytest.raises(ValueError):
        MeasurementEvidence(
            pair_track_ids=[1, 2],
            method="ground_homography",
            metric_valid=True,
            gap_min_m=None,
            validity="invalid",
            invalid_reason="calibration_missing",
        )


def test_license_whitelist_blocks_agpl_and_noncommercial():
    assert license_allowed("Apache-2.0")
    assert license_allowed("MIT")
    assert not license_allowed("AGPL-3.0")
    assert not license_allowed("CC-BY-NC-4.0")


def test_model_manifest_refs_are_relative_and_hash_shaped():
    manifest = ModelManifest(
        models=[
            ModelEntry(
                model_id="road_user_dfine_s",
                version="1.0.0",
                task="detection",
                path="var/models/road_user_dfine_s.onnx",
                sha256="0" * 64,
                license="Apache-2.0",
                source="unit-test",
                input_size=[960, 960],
                class_map={"0": "person"},
                status=ModelStatus.MISSING,
            )
        ]
    )
    payload = manifest.model_dump(mode="json")
    assert not payload["models"][0]["path"].startswith("/")
    schema = _schema("model-manifest.schema.json")
    jsonschema.validate(payload, schema)


def test_perception_record_roundtrip_schema():
    scene = SceneProfile(
        route_id="dashcam_general",
        camera_mode=CameraMode.DASHCAM,
        scene_type=SceneType.OTHER,
        width=1280,
        height=720,
        notes=["车载：尺度-TTC"],
    )
    record = PerceptionRecord(
        schema_version="1.0",
        run_id="run_001",
        video_id="video_001",
        generated_at="2026-10-21T00:00:00+00:00",
        degraded=False,
        scene=scene,
        calibration=CalibrationProfile(
            method="scale_ttc", metric_valid=False, notes=["无绝对米制"]
        ),
        tracks=[],
        measurements=[],
        model_refs=[
            {
                "model_id": "yolox_s_coco",
                "version": "0.1",
                "sha256": "0" * 64,
                "license": "Apache-2.0",
                "status": "available",
            }
        ],
    )
    payload = record.model_dump(mode="json")
    jsonschema.validate(payload, _schema("perception-evidence.schema.json"))


def test_benchmark_manifest_contract():
    path = REPO / "eval" / "bench" / "traffic_quality_v1" / "manifest.yaml"
    if not path.exists():
        pytest.skip("分层评测清单尚未生成")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    jsonschema.validate(data, _schema("benchmark-manifest.schema.json"))
    cases = data.get("cases") or []
    assert len(cases) >= 60
    hard = sum(1 for c in cases if c.get("hard_negative"))
    assert hard / len(cases) >= 0.5
