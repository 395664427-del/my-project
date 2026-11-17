"""043 T072 explicit zoom ROI and coordinate-space gates."""
from __future__ import annotations

import pytest

from panoptes.agent import agent_runtime, eyes, eyes_tools
from panoptes.agent import scene_guard
from unit.test_eyes_tools import _invoke, _resolved, _scope, _video


@pytest.fixture()
def video_env(tmp_path, monkeypatch):
    path = _video(tmp_path)
    video = {"id": "v1", "rel_path": path.name, "duration_s": 6.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *args, **kwargs: dict(video))
    monkeypatch.setattr(scene_guard, "cached", lambda *args, **kwargs: {"domain": "rail_transit"})
    return tmp_path


def test_zoom_without_roi_never_defaults_to_central_crop(tmp_path) -> None:
    video = _video(tmp_path)
    payload, evidence = eyes_tools.inspect_window(
        video, tool="zoom", start_s=0.0, end_s=1.0,
        duration_s=6.0, policy=eyes_tools.scene_policy("rail_transit"),
    )
    assert not evidence.ok
    assert evidence.frames_b64 == []
    assert payload["error"] == "tool_unavailable"
    assert payload["reason"] == "roi_required"
    assert "region" not in payload or payload["region"] is None


def test_normalized_xyxy_roi_is_converted_to_pixel_xywh(tmp_path) -> None:
    video = _video(tmp_path)
    payload, evidence = eyes_tools.inspect_window(
        video, tool="zoom", start_s=0.0, end_s=1.0,
        duration_s=6.0, policy=eyes_tools.scene_policy("rail_transit"),
        roi=[0.1, 0.1, 0.5, 0.6], coordinate_space="normalized_xyxy",
    )
    assert evidence.ok
    assert payload["region"] == [32, 18, 128, 90]
    assert payload["coordinate_space"] == "normalized_xyxy"
    assert payload["scale"] > 0


@pytest.mark.parametrize(
    ("roi", "space", "code"),
    [
        ([0.0, 0.0, 0.0, 1.0], "normalized_xyxy", "roi_empty"),
        ([2.0, 0.0, 3.0, 1.0], "normalized_xyxy", "roi_out_of_bounds"),
        ([0.1, 0.1, 0.2, 0.2], "unknown_space", "roi_coordinate_space_invalid"),
    ],
)
def test_invalid_roi_is_rejected(tmp_path, roi, space, code) -> None:
    video = _video(tmp_path)
    payload, evidence = eyes_tools.inspect_window(
        video, tool="zoom", start_s=0.0, end_s=1.0,
        duration_s=6.0, policy=eyes_tools.scene_policy("rail_transit"),
        roi=roi, coordinate_space=space,
    )
    assert not evidence.ok
    assert payload["error"] == "tool_unavailable"
    assert payload["reason"] == code


def test_runtime_rejects_missing_roi_before_model_or_decode(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-roi", resolved=_resolved(), model="vision-model")
    payload = _invoke(tools, tool="zoom", start_s=0.0, end_s=1.0)
    assert payload["error"] == "roi_required"
    assert payload["reason_code"] == "roi_required"
    assert "不会默认裁中央 50%" in payload["hint"]


def test_doubt_defaults_remain_pixel_xywh_for_legacy_callers() -> None:
    assert eyes.Doubt(bbox=(1, 2, 3, 4)).coordinate_space == "pixel_xywh"
