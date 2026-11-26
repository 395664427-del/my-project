"""032 Phase C：真实端口适配（T035–T038 / T041）。

测的是"适配层有没有如实说话"，不是"看得准不准"：

- 能解码的窗口要真的解出帧，并落进 `inspected`；
- 缺能力（目录/检索/测量/跟踪/OCR/语音）必须返回 `unavailable` 且**说清缺什么**；
- **看过优先于失败**：同一段先失败后真的看过，缺口里不能再报这一段。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from panoptes.agent.loop import coverage as cov_mod
from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import transitions as tr
from panoptes.agent.loop.adapters import RealPorts
from panoptes.agent.loop.state import InvestigationState

pytestmark = pytest.mark.unit


def _video(tmp_path: Path, *, seconds: float = 4.0, fps: float = 10.0) -> Path:
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 180))
    for i in range(int(seconds * fps)):
        frame = np.full((180, 320, 3), 30, dtype=np.uint8)
        frame[60:150, 20 + (i * 6) % 240: 80 + (i * 6) % 240] = 220
        writer.write(frame)
    writer.release()
    return path


def _state(duration: float) -> InvestigationState:
    return InvestigationState.new(question="有没有值得看的事", lang="zh", video_id="v1",
                                  duration_s=duration, fps_measured=10.0).start(
        first_op="catalog", coverage_ratio=1.0)


def test_scan_samples_real_frames_and_marks_sampled(tmp_path: Path) -> None:
    path = _video(tmp_path)
    state = _state(4.0)
    ports = RealPorts(path=path)
    action = {"op": "scan", "args": {"span": {"t_start": 0.0, "t_end": 4.0}},
              "why": {"text": "先粗看", "lang": "zh"},
              "expect": {"text": "拿到像素", "lang": "zh"}, "purpose": "explore"}
    executed = execute_mod.execute(action, state, ports)
    obs = executed.observation
    assert obs["degraded"] is None
    assert obs["frames"]["count"] >= 2
    assert obs["payload"]["fields"]["interpreted"] is False
    assert "未做语义解读" in obs["payload"]["summary"]["text"]
    merged = execute_mod.merge_observation(state, executed, action)
    assert not merged.coverage["inspected"], merged.coverage
    assert merged.coverage["sampled"], merged.coverage
    assert merged.coverage["sampled"][0]["density"]["count"] >= 2


def test_focus_honours_requested_frame_count(tmp_path: Path) -> None:
    path = _video(tmp_path)
    state = _state(4.0)
    ports = RealPorts(path=path)
    action = {"op": "focus", "args": {"span": {"t_start": 0.0, "t_end": 2.0}, "frames": 6,
                                      "roi": {"x": 0, "y": 0, "w": 320, "h": 180}},
              "why": {"text": "细看", "lang": "zh"},
              "expect": {"text": "多看几帧", "lang": "zh"}, "purpose": "explore"}
    executed = execute_mod.execute(action, state, ports)
    assert executed.observation["degraded"] is None
    assert 1 <= executed.observation["frames"]["count"] <= 6


def test_catalog_without_db_is_honest() -> None:
    result = RealPorts().catalog(span={"t_start": 0.0, "t_end": 10.0})
    assert result.failed
    assert result.degraded["reason_code"] == "unavailable"
    assert "数据库" in result.degraded["message_zh"]


def test_skim_without_index_is_honest() -> None:
    result = RealPorts().skim(span={"t_start": 0.0, "t_end": 10.0}, cue="车")
    assert result.failed
    assert "索引" in result.degraded["message_zh"]


@pytest.mark.parametrize("method,kwargs,needle", [
    # T113：measure/track/read_text 已接线，缺的是"参数/实体表/视觉档案"，不再是"未接"。
    ("measure", {"span": {"t_start": 0, "t_end": 1}, "entities": []}, "两个目标标签"),
    ("track", {"span": {"t_start": 0, "t_end": 1}, "entity_id": "e1"}, "实体登记表"),
    ("read_text", {"span": {"t_start": 0, "t_end": 1}, "frames": 1}, "视觉档案"),
    # 仍未接线的两个原语保持原口径。
    ("search_speech", {"span": {"t_start": 0, "t_end": 1}, "query": "x"}, "语音后端"),
    ("review", {"finding_id": "fnd_1", "evidence_ids": ["obs_1"]}, "复核"),
])
def test_unwired_capabilities_say_what_is_missing(method: str, kwargs: dict, needle: str) -> None:
    result = getattr(RealPorts(), method)(**kwargs)
    assert result.failed, method
    assert needle in result.degraded["message_zh"]


def test_scan_without_path_is_honest() -> None:
    result = RealPorts().scan(span={"t_start": 0.0, "t_end": 1.0}, frames=4, fps=0.0)
    assert result.failed and "视频文件" in result.degraded["message_zh"]


def test_inspected_supersedes_earlier_failure() -> None:
    """回归：先失败后看过，缺口里不能再出现这一段（账本自相矛盾）。"""
    cov = cov_mod.merge(cov_mod.empty(60.0),
                        {"failed": [{"t_start": 0.0, "t_end": 30.0,
                                     "reason_code": "unavailable"}]})
    assert cov_mod.gaps(cov)[0]["kind"] == "failed"
    cov = cov_mod.merge(cov, {"inspected": [{"t_start": 0.0, "t_end": 10.0,
                                             "precision": "fine"}]})
    kinds = [(g["t_start"], g["t_end"], g["kind"]) for g in cov_mod.gaps(cov)]
    assert (0.0, 10.0, "unknown") not in kinds
    assert (10.0, 30.0, "failed") in kinds
    assert (30.0, 60.0, "unknown") in kinds
    # 账本必须平：已计 + 未看 == 时长
    unknown = cov_mod.total_seconds(cov_mod._bucket_spans(cov, "unknown"))
    assert abs(float(cov["accounted_s"]) + unknown - 60.0) < 1e-6


def test_decide_accepts_scan_on_whole_video(tmp_path: Path) -> None:
    """拆墙的行为验证：`scan(0, duration)` 不再被场景窗口截断。"""
    path = _video(tmp_path, seconds=20.0)
    state = _state(20.0)
    decision = tr.decide(state, {
        "op": "scan", "args": {"span": {"t_start": 0.0, "t_end": 20.0}},
        "why": {"text": "整段粗看", "lang": "zh"},
        "expect": {"text": "覆盖全片", "lang": "zh"}, "purpose": "explore"})
    assert decision.accepted, decision.detail_zh
    executed = execute_mod.execute(decision.action, decision.state, RealPorts(path=path))
    merged = execute_mod.merge_observation(decision.state, executed, decision.action)
    assert not merged.coverage["inspected"], merged.coverage
    assert merged.coverage["sampled"], merged.coverage
    span = executed.observation["span"]
    assert span["t_end"] == pytest.approx(20.0)


def test_span_rounded_up_is_not_out_of_scope() -> None:
    """真实素材回归：时长 13.9666s，若把上界 round 成 13.97 就会被判越界。

    这是合成夹具抓不到的一类 bug——夹具时长总是整数秒。判定容差取 1ms。
    """
    state = InvestigationState.new(question="q", lang="zh", video_id="v1",
                                   duration_s=13.9666, fps_measured=30.0).start(
        first_op="catalog", coverage_ratio=1.0)
    decision = tr.decide(state, {
        "op": "scan", "args": {"span": {"t_start": 0.0, "t_end": 13.9666}},
        "why": {"text": "整段粗看", "lang": "zh"},
        "expect": {"text": "覆盖全片", "lang": "zh"}, "purpose": "explore"})
    assert decision.accepted, decision.detail_zh


def test_round_up_beyond_duration_is_still_rejected() -> None:
    """容差不能变成放水：超出 1 秒仍然必须拒绝。"""
    state = InvestigationState.new(question="q", lang="zh", video_id="v1",
                                   duration_s=10.0, fps_measured=25.0).start(
        first_op="catalog", coverage_ratio=1.0)
    decision = tr.decide(state, {
        "op": "scan", "args": {"span": {"t_start": 0.0, "t_end": 11.0}},
        "why": {"text": "越界", "lang": "zh"},
        "expect": {"text": "x", "lang": "zh"}, "purpose": "explore"})
    assert decision.rejection == "span_out_of_scope"
