"""T113：RealPorts 三个端口接线后的行为契约。

只验证**适配层的确定性行为**：依赖缺失时返回 unavailable（带双语原因）、
有依赖时把工具结果翻成 `PortResult`。真实检测器/视觉档案不在单测里跑。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.loop.adapters import RealPorts, _best_box
from panoptes.agent.tools import registry as tools_registry
from panoptes.smallmodel.types import Detection


def _ports(**over) -> RealPorts:
    base = dict(path="/tmp/none.mp4", lang="zh", describer=None)
    base.update(over)
    return RealPorts(**base)


def _det(label: str, conf: float, bbox=(0.0, 0.0, 10.0, 10.0)) -> Detection:
    return Detection(t_s=0.0, frame_index=0, label=label, confidence=conf, bbox=bbox)


def _window(monkeypatch, dets, *, fps: float = 2.0):
    images = [object(), object()]
    times = [0.0, 0.5]
    per_frame = [dets, dets]
    monkeypatch.setattr(
        RealPorts, "_window_detections",
        lambda self, span, fps=2.0, classes=None, max_frames=12:
            (images, times, per_frame, fps))
    return images


# ---------------------------------------------------------------------------
# _best_box
# ---------------------------------------------------------------------------

def test_best_box_picks_highest_confidence_of_label() -> None:
    det = _best_box([_det("person", 0.3, (1, 2, 3, 4)), _det("car", 0.9),
                     _det("person", 0.8, (5, 6, 7, 8))], "person")
    assert det == (5.0, 6.0, 7.0, 8.0)
    assert _best_box([_det("car", 0.9)], "person") is None


# ---------------------------------------------------------------------------
# measure
# ---------------------------------------------------------------------------

def test_measure_requires_exactly_two_labels() -> None:
    result = _ports().measure(span={"t_start": 0, "t_end": 1}, entities=["person"])
    assert result.ok is False
    assert result.degraded["reason_code"] == "entities_required"
    assert result.degraded["message_zh"] and result.degraded["message_en"]


def test_measure_valid_maps_to_measured(monkeypatch) -> None:
    _window(monkeypatch, [_det("person", 0.9), _det("car", 0.8)])
    from panoptes.agent.tools import measure as measure_tool

    canned = {"value": 12.5, "unit": "px", "method": "gap_scan.v1",
              "validity": "valid", "reason": "", "reason_en": "", "reason_code": "",
              "metric": "gap", "fps": 2.0, "density": {"frames": 2, "span_s": 1.0, "fps": 2.0},
              "zero_kind": None, "cross_check": {}, "span": {"t_start": 0, "t_end": 1}}
    monkeypatch.setattr(measure_tool, "measure_window", lambda *a, **k: dict(canned))
    monkeypatch.setattr(measure_tool, "coverage_delta", lambda *a, **k: {
        "measured": [{"t_start": 0, "t_end": 1, "metric": "gap",
                      "method": "gap_scan.v1", "validity": "valid"}]})

    result = _ports().measure(span={"t_start": 0, "t_end": 1},
                              entities=["person", "car"])
    assert result.ok is True
    assert result.fields["value"] == 12.5
    assert result.fields["method"] == "gap_scan.v1"
    assert result.coverage_delta["measured"]
    assert "12.5" in result.summary


def test_measure_invalid_is_failed_with_reason(monkeypatch) -> None:
    _window(monkeypatch, [_det("person", 0.9), _det("car", 0.8)])
    from panoptes.agent.tools import measure as measure_tool

    canned = {"value": None, "unit": "px", "method": "gap_scan.v1",
              "validity": "invalid", "reason": "像素扫描退化且框重叠",
              "reason_en": "pixel scan degraded and boxes overlap",
              "reason_code": "box_overlap_unverified", "metric": "gap", "fps": 2.0,
              "density": {"frames": 2, "span_s": 1.0, "fps": 2.0},
              "zero_kind": None, "cross_check": {}, "span": {"t_start": 0, "t_end": 1}}
    monkeypatch.setattr(measure_tool, "measure_window", lambda *a, **k: dict(canned))
    monkeypatch.setattr(measure_tool, "coverage_delta", lambda *a, **k: {
        "failed": [{"t_start": 0, "t_end": 1, "reason_code": "box_overlap_unverified"}]})

    result = _ports().measure(span={"t_start": 0, "t_end": 1},
                              entities=["person", "car"])
    assert result.ok is False
    assert result.degraded["reason_code"] == "box_overlap_unverified"
    assert result.coverage_delta["failed"]
    assert result.fields["validity"] == "invalid"


# ---------------------------------------------------------------------------
# track
# ---------------------------------------------------------------------------

def test_track_rejects_entity_id_without_registry() -> None:
    result = _ports().track(span={"t_start": 0, "t_end": 1}, entity_id="ent_1")
    assert result.ok is False
    assert result.degraded["reason_code"] == "entity_registry_missing"


def test_track_maps_tracks_and_breaks(monkeypatch) -> None:
    _window(monkeypatch, [_det("person", 0.9)])
    from panoptes.agent.tools import track as track_tool

    monkeypatch.setattr(track_tool, "track_window", lambda *a, **k: {
        "available": True, "method": "mot.v1",
        "tracks": [{"track_id": 1, "breaks": [{"at_s": 1.0, "reason": "gap"}]}],
        "merge_suggestions": [], "merge_rejected": [], "scene_cuts": [],
    })
    result = _ports().track(span={"t_start": 0, "t_end": 1}, classes=["person"])
    assert result.ok is True
    assert result.fields["breaks"][0]["reason"] == "gap"
    assert result.fields["method"] == "mot.v1"


# ---------------------------------------------------------------------------
# read_text
# ---------------------------------------------------------------------------

def test_read_text_without_vision_is_unavailable() -> None:
    result = _ports(describer=None).read_text(span={"t_start": 0, "t_end": 1})
    assert result.ok is False
    assert result.degraded["reason_code"] == "vision_unavailable"


def test_read_text_with_fake_describer(monkeypatch) -> None:
    class _FakeDescriber:
        available = True

        def describe(self, frames, *, question, span):
            assert frames and question
            return SimpleNamespace(ok=True, text="亚朵酒店 12:01")

    monkeypatch.setattr(
        RealPorts, "_window_raw",
        lambda self, span, fps=2.0, width=640, max_frames=12:
            SimpleNamespace(b64_jpegs=["eA==", "eA=="], timestamps=[0.0, 0.5]))
    result = _ports(describer=_FakeDescriber()).read_text(
        span={"t_start": 0, "t_end": 1})
    assert result.ok is True
    assert result.fields["text"] == "亚朵酒店 12:01"
    assert result.coverage_delta["sampled"][0]["tool"] == "read_text"


# ---------------------------------------------------------------------------
# 目录口径：degraded 必须给原因，且三个端口不再报 missing
# ---------------------------------------------------------------------------

def test_registry_reports_degraded_with_reason() -> None:
    rows = {row["op"]: row for row in tools_registry.describe("zh")}
    for op in ("measure", "track", "read_text"):
        assert rows[op]["status"] == "degraded", op
        assert rows[op]["note"], f"{op} degraded 必须说明依赖"
