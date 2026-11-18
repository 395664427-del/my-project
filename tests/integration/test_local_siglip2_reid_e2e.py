"""046 US6 (T038): End-to-end local SigLIP2 ReID verification on real decoded video crops.

Verifies:
- Real `.mp4` video encoding/decoding -> bounding-box crop extraction -> ONNX SigLIP2
  `OpenReIDProvider(enable_local_siglip2=True, model_dir=var/models/siglip2-base-patch16-224)`
- `reid_extract` & `reid_compare` match wing-a-primitives schema.
- Same-appearance cross-camera crop cosine exceeds cross-appearance cosine.
- Explicit uncalibrated boundary: `feature_space.calibrated is False`,
  `candidate_only is True`, `identity_claim is False`,
  `relation_type == "appearance_candidate"`.
- Fail-closed behavior when `enable_local_siglip2` is omitted or `model_dir` lacks weights.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.tools.reid import project_reid_evidence, reid_compare, reid_extract
from panoptes.providers.open_reid import OpenReIDProvider

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = REPO_ROOT / "var" / "models" / "siglip2-base-patch16-224"
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validate(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/AppearanceReIDResult",
    }
    core_keys = set(schema["$defs"]["AppearanceReIDResult"]["properties"].keys())
    Draft202012Validator(sub).validate({k: v for k, v in payload.items() if k in core_keys})


def _write_two_camera_mp4s(tmp_path: Path) -> tuple[Path, Path]:
    """Generate two deterministic .mp4 clips with visually distinct subjects across cameras."""
    cam1 = tmp_path / "cam1.mp4"
    cam2 = tmp_path / "cam2.mp4"
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")

    # Cam 1 (320x240): Subject A (vivid blue body + yellow shoulder band) on left,
    # Subject B (bright crimson body + white cross band) on right.
    w1 = cv2.VideoWriter(str(cam1), fourcc, 5.0, (320, 240))
    assert w1.isOpened()
    for idx in range(5):
        frame = np.full((240, 320, 3), 210, dtype=np.uint8)
        # Asphalt / floor texture
        frame[150:, :] = (165, 165, 165)
        dx = idx * 3
        # Subject A crop box around (20+dx, 40) -> (120+dx, 200) (BGR!)
        cv2.rectangle(frame, (30 + dx, 60), (110 + dx, 190), (210, 40, 20), -1)
        cv2.rectangle(frame, (30 + dx, 65), (110 + dx, 92), (30, 230, 240), -1)
        cv2.circle(frame, (70 + dx, 48), 14, (170, 190, 225), -1)
        # Subject B crop box around (195, 45) -> (285, 200) (BGR!)
        cv2.rectangle(frame, (200, 62), (280, 192), (30, 30, 220), -1)
        cv2.rectangle(frame, (215, 75), (265, 130), (245, 245, 245), -1)
        cv2.circle(frame, (240, 48), 14, (120, 150, 200), -1)
        w1.write(frame)
    w1.release()

    # Cam 2 (320x240): Subject A re-appears under slightly darker lighting & shifted position.
    w2 = cv2.VideoWriter(str(cam2), fourcc, 5.0, (320, 240))
    assert w2.isOpened()
    for idx in range(5):
        frame = np.full((240, 320, 3), 185, dtype=np.uint8)
        frame[150:, :] = (135, 135, 135)
        dx = idx * 4
        cv2.rectangle(frame, (120 + dx, 55), (200 + dx, 185), (200, 45, 25), -1)
        cv2.rectangle(frame, (120 + dx, 60), (200 + dx, 87), (25, 215, 225), -1)
        cv2.circle(frame, (160 + dx, 43), 14, (160, 180, 215), -1)
        w2.write(frame)
    w2.release()
    return cam1, cam2


def _read_crop(video_path: Path, frame_idx: int, box_xyxy: tuple[int, int, int, int]) -> np.ndarray:
    cap = cv2.VideoCapture(str(video_path))
    assert cap.isOpened()
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
    ok, frame = cap.read()
    cap.release()
    assert ok and frame is not None
    x1, y1, x2, y2 = box_xyxy
    crop = frame[y1:y2, x1:x2]
    assert crop.size > 0 and crop.shape[0] >= 16 and crop.shape[1] >= 16
    return crop


def test_default_reid_provider_remains_fail_closed_even_when_siglip2_weights_exist(tmp_path: Path) -> None:
    default_provider = OpenReIDProvider()
    assert default_provider.available is False

    missing_provider = OpenReIDProvider(enable_local_siglip2=True, model_dir=tmp_path / "missing_weights")
    assert missing_provider.available is False

    gap = reid_compare(
        None,
        None,
        subject_track_id="trk_a",
        object_track_id="trk_b",
        subject_source_id="v_1",
        object_source_id="v_2",
        provider=missing_provider,
    )
    _validate(gap)
    assert gap["available"] is False
    assert gap["status"] == "capability_gap"
    assert gap["error"] == "reid_provider_unavailable"
    assert gap["identity_claim"] is False


def test_local_siglip2_reid_e2e_on_real_video_crops_enforces_uncalibrated_boundary(tmp_path: Path) -> None:
    vision_onnx = MODEL_DIR / "onnx" / "vision_model_int8.onnx"
    if not vision_onnx.is_file():
        pytest.skip(f"Local SigLIP2 ONNX weights absent: {vision_onnx}")

    cam1, cam2 = _write_two_camera_mp4s(tmp_path)
    crop_cam1_a_0 = _read_crop(cam1, 0, (22, 32, 118, 198))
    crop_cam1_a_1 = _read_crop(cam1, 3, (31, 32, 127, 198))
    crop_cam1_b_0 = _read_crop(cam1, 0, (192, 32, 288, 198))
    crop_cam2_a_0 = _read_crop(cam2, 1, (116, 28, 212, 194))

    provider = OpenReIDProvider(enable_local_siglip2=True, model_dir=MODEL_DIR)
    assert provider.available is True
    assert provider.feature_space is not None
    assert provider.feature_space.calibrated is False
    assert provider.feature_space.metric == "cosine"
    assert provider.feature_space.embedding_dim == 768

    ext_cam1_a = reid_extract(
        [crop_cam1_a_0, crop_cam1_a_1],
        track_id="trk_cam1_a",
        source_id="v_cam1",
        window={"t_start": 0.0, "t_end": 0.8},
        provider=provider,
    )
    ext_cam2_a = reid_extract(
        [crop_cam2_a_0],
        track_id="trk_cam2_a",
        source_id="v_cam2",
        window={"t_start": 1.0, "t_end": 1.6},
        provider=provider,
    )
    ext_cam1_b = reid_extract(
        [crop_cam1_b_0],
        track_id="trk_cam1_b",
        source_id="v_cam1",
        window={"t_start": 0.0, "t_end": 0.8},
        provider=provider,
    )

    for ext in (ext_cam1_a, ext_cam2_a, ext_cam1_b):
        assert ext["available"] is True
        assert len(ext["embedding"]) == 768
        assert ext["feature_space"]["calibrated"] is False
        assert ext["candidate_only"] is True
        assert ext["identity_claim"] is False

    same_subject_cmp = reid_compare(
        ext_cam1_a["embedding"],
        ext_cam2_a["embedding"],
        subject_track_id="trk_cam1_a",
        object_track_id="trk_cam2_a",
        subject_source_id="v_cam1",
        object_source_id="v_cam2",
        subject_window={"t_start": 0.0, "t_end": 0.8},
        object_window={"t_start": 1.0, "t_end": 1.6},
        provider=provider,
    )
    diff_subject_cmp = reid_compare(
        ext_cam1_a["embedding"],
        ext_cam1_b["embedding"],
        subject_track_id="trk_cam1_a",
        object_track_id="trk_cam1_b",
        subject_source_id="v_cam1",
        object_source_id="v_cam1",
        subject_window={"t_start": 0.0, "t_end": 0.8},
        object_window={"t_start": 0.0, "t_end": 0.8},
        provider=provider,
    )

    _validate(same_subject_cmp)
    _validate(diff_subject_cmp)
    assert same_subject_cmp["available"] is True
    assert same_subject_cmp["cosine_similarity"] > diff_subject_cmp["cosine_similarity"]
    assert same_subject_cmp["feature_space"]["calibrated"] is False
    assert same_subject_cmp["candidate_only"] is True
    assert same_subject_cmp["identity_claim"] is False
    assert same_subject_cmp["identity_claim_prohibited"] is True
    assert same_subject_cmp["relation_type"] == "appearance_candidate"

    obs, rel = project_reid_evidence(
        same_subject_cmp,
        investigation_id="inv_siglip2_e2e",
        tenant_id="t1",
        user_id="u1",
        source_id="v_cam1",
    )
    assert obs.validity.state == "valid"
    assert rel is not None
    assert rel.relation_type == "appearance_candidate"
