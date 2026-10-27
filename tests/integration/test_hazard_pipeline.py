"""hazard 链路：小模型候选 → VLM 复核 → 报告/观影包。

用 monkeypatch 替换小模型（避免测试依赖 34MB ONNX 权重与真实视频），
VLM 用桩客户端；真实小模型/真实视频由 eval/hazard 手动回归验证。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from panoptes.config import RunConfig
from panoptes.llm.client import LLMResult
from panoptes.pipeline import hazard_pipeline
from panoptes.pipeline.orchestrator import run_analysis
from panoptes.scenario import loader
from panoptes.smallmodel.types import (
    EvidenceFrame,
    SmallModelEvent,
    SmallModelResult,
    Track,
    TrackPoint,
)


def _make_video(path: Path) -> None:
    import cv2

    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), 20, (320, 180)
    )
    assert writer.isOpened()
    for i in range(50):
        frame = np.full((180, 320, 3), 80, dtype=np.uint8)
        frame[120:180, :] = 55
        cv2.line(frame, (0, 140), (320, 120), (210, 210, 210), 1)
        if i >= 15:
            cv2.rectangle(frame, (140, 140), (220, 155), (245, 245, 245), -1)
        writer.write(frame)
    writer.release()


def _fake_small(video_path, profile, pack, out_dir, *, lang="zh"):
    out_dir = Path(out_dir)
    ev_dir = out_dir / "frames"
    ev_dir.mkdir(parents=True, exist_ok=True)
    import cv2

    image = np.zeros((90, 160, 3), dtype=np.uint8)
    cv2.rectangle(image, (20, 30), (140, 70), (240, 240, 240), -1)
    cv2.imwrite(str(ev_dir / "synth.jpg"), image)
    track = Track(
        track_id=1,
        label="white_object",
        source="white_blob",
        points=[
            TrackPoint(t_s=0.5, frame_index=10, bbox=(120.0, 120.0, 80.0, 15.0), confidence=0.8),
            TrackPoint(t_s=1.2, frame_index=24, bbox=(140.0, 140.0, 80.0, 15.0), confidence=0.8),
        ],
    )
    event = SmallModelEvent(
        type_id="debris_spill",
        t_start=0.5,
        t_end=1.8,
        confidence=0.8,
        metric="white_static",
        tracks=[track],
        metrics={
            "color_zh": "白色", "color_en": "white",
            "type_zh": "物体", "type_en": "object",
            "pos_zh": "画面中央", "pos_en": "center",
            "frame_w": 320, "frame_h": 180,
            "persist_s": 1.3,
        },
        evidence=[EvidenceFrame(t_s=1.0, image="frames/synth.jpg", boxes=[[140, 140, 80, 15]])],
        description_zh="画面中央的路面上出现白色面状物。",
        description_en="A white object appeared on the roadway at the center.",
        source_engine="white_blob",
    )
    return SmallModelResult(
        available=True,
        engine="white_blob",
        elapsed_s=0.05,
        frames_analyzed=20,
        events=[event],
        notes=["合成小模型：1 个候选"],
        notes_en=["Synthetic small model: 1 candidate"],
    )


class _StubVLM:
    gateway_id = "stub"

    def __init__(self, is_hazard: bool = True) -> None:
        self.is_hazard = is_hazard

    def call_vision(self, frames, prompt, *, model="stub", max_tokens=900, **kw):
        match = re.search(r"t=([\d.]+)-([\d.]+)s", prompt)
        t_start, t_end = (float(match.group(1)), float(match.group(2))) if match else (0.0, 1.0)
        payload = {
            "is_hazard": self.is_hazard,
            "type_id": "debris_spill",
            "t_start": t_start,
            "t_end": t_end,
            "confidence": 0.84,
            "severity": "high",
            "description_zh": "画面中央路面上有一块白色板材，后方车辆仍可绕行。",
            "description_en": "A white panel is lying on the roadway at the center; following traffic can still pass.",
            "surroundings_zh": "周边有车辆通行，地点与天气未知。",
            "surroundings_en": "Traffic is present nearby; location and weather are unknown.",
            "source_zh": "可能由货车遗撒，尚不确定。",
            "source_en": "Possibly spilled from a truck; uncertain.",
            "reason_zh": "连续帧中白板与路面相对静止。" if self.is_hazard else "只是路面反光，不是抛洒物。",
            "reason_en": "The panel is static relative to the road." if self.is_hazard else "It is only road glare, not debris.",
        }
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False),
            latency_s=0.02,
            input_tokens=1000,
            output_tokens=180,
            model=model,
        )


def _run(tmp_path: Path, monkeypatch, *, is_hazard: bool = True, lang: str = "en"):
    video = tmp_path / "synthetic.mp4"
    _make_video(video)
    monkeypatch.setattr(hazard_pipeline, "analyze_hazards", _fake_small)
    cfg = RunConfig(out_dir=tmp_path / "runs", lang=lang, fast_model="stub-vlm")
    return run_analysis(
        str(video), cfg, pack=loader.load("road_debris"),
        client=_StubVLM(is_hazard=is_hazard), count_frames=True,
    )


def test_hazard_pipeline_produces_reportable_event(tmp_path, monkeypatch):
    result = _run(tmp_path, monkeypatch)
    assert result.exit_code == 0
    assert len(result.events) == 1
    event = result.events[0]
    assert event.reportable
    assert event.name_en == "Spilled cargo"
    assert event.evidence.measurement is not None
    assert event.evidence.measurement.method == "smallmodel_track"
    out = Path(result.out_dir)
    for name in ("report.en.md", "report.zh.md", "events.json", "run_log.json", "player_package.json"):
        assert (out / name).is_file(), name
    run_log = json.loads((out / "run_log.json").read_text(encoding="utf-8"))
    assert run_log["mode"] == "hazard"
    assert run_log["hazard"]["confirmed"] == 1
    assert run_log["hazard"]["smallmodel"]["available"] is True
    stats = run_log["stats"]
    assert stats["end_to_end_s"] is not None
    assert stats["end_to_end_s"] >= stats["total_duration_s"] - 0.01
    assert stats["stage_durations_s"]["P6"] >= 0.0
    assert run_log["hazard"]["latency"]["total_s"] == stats["end_to_end_s"]
    package = json.loads((out / "player_package.json").read_text(encoding="utf-8"))
    assert package["layers"]["focus"]["state"] == "measured"
    assert package["layers"]["sweep"]["state"] == "skipped"
    english = (out / "report.en.md").read_text(encoding="utf-8")
    assert "Spilled cargo" in english
    assert "Large-model review (VLM)" in english
    # 结论必须先说清"是什么"，而不是只列证据
    assert "Explicit conclusion" in english
    assert "Road traffic accident risk · Spilled cargo" in english
    assert "Suspected Spilled cargo" not in english
    assert "Checked scope" in english
    assert "Not detected" in english
    assert "No vehicle collision confirmed" not in english, \
        "road_debris 场景包不检查碰撞，不要在结论里加入无关的碰撞排除句"
    # 报告必须是结论优先的结构化版式，而不是证据流水账
    for heading in (
        "At a glance",
        "Qualitative analysis",
        "Quantitative analysis",
        "Large-model review",
        "Risk assessment",
        "Possible source",
    ):
        assert heading in english, f"report missing structured section: {heading}"
    assert "| Metric | Value | Note |" in english
    assert "| Persistence | 1.30s |" in english
    assert "| Analysis resolution | 320×180 |" in english
    assert "| End-to-end time |" in english
    assert "| Sum of measured stages |" in english
    assert "| Report generation |" in english
    assert "Not separately timed" not in english
    # 原始 JSON 只能作为结构化表格的输入，不能直接倒进正文
    assert '{"persist_s"' not in english
    # 证据帧必须是可渲染的图片引用，而不是只在正文里列路径
    assert "](frames/synth.jpg)" in english
    assert "- `frames/synth.jpg`" not in english
    html = (out / "report.en.html").read_text(encoding="utf-8")
    assert '<img src="frames/synth.jpg"' in html


def test_hazard_pipeline_records_rejected_candidate(tmp_path, monkeypatch):
    result = _run(tmp_path, monkeypatch, is_hazard=False)
    assert result.exit_code == 0
    assert result.events == []
    out = Path(result.out_dir)
    run_log = json.loads((out / "run_log.json").read_text(encoding="utf-8"))
    assert run_log["hazard"]["confirmed"] == 0
    assert run_log["hazard"]["rejected"]
    english = (out / "report.en.md").read_text(encoding="utf-8")
    assert "was rejected by the large model" in english
    # 被否定的候选不能出现在事件时间线
    assert "| 0.5" not in english


def test_hazard_pipeline_queue_without_small_candidate_is_honest(tmp_path, monkeypatch):
    def _empty(video_path, profile, pack, out_dir, *, lang="zh"):
        return SmallModelResult(
            available=True, engine="white_blob", elapsed_s=0.01, frames_analyzed=20,
            events=[], notes=["小模型未产生候选"], notes_en=["Small model produced no candidate"],
        )

    monkeypatch.setattr(hazard_pipeline, "analyze_hazards", _empty)
    video = tmp_path / "synthetic.mp4"
    _make_video(video)
    cfg = RunConfig(out_dir=tmp_path / "runs", lang="en", fast_model="stub-vlm")
    result = run_analysis(
        str(video), cfg, pack=loader.load("road_debris"),
        client=_StubVLM(), count_frames=True,
    )
    assert result.exit_code == 0
    assert result.events == []
    english = (Path(result.out_dir) / "report.en.md").read_text(encoding="utf-8")
    assert "This does not mean" not in english  # 不允许出现"没检出=安全"的措辞
    assert "no candidate" in english.lower() or "no confirmed event" in english.lower()
