"""报告叙述层测试（2026-10-20）。

守三件事：
1. 场景/地点/拍摄时间只从证据与视频元数据来；未知必须显式写未知。
2. 逐事件必须拆出连续观察、窗口观察、周边、定性、定量；不能只剩“类型+置信度”。
3. 模型提到碰撞线索但 L4 未收口时，报告只能写“疑似”，不得写成已确认事故。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))

from panoptes.models.budget import BudgetLedger  # noqa: E402
from panoptes.models.event import (  # noqa: E402
    ConfirmationState,
    Event,
    EventLabel,
    EventType,
    Severity,
)
from panoptes.models.evidence import (  # noqa: E402
    Entity,
    Evidence,
    Measurement,
    MeasurementVerdict,
)
from panoptes.models.profile import AnalysisPlan, VideoProfile  # noqa: E402
from panoptes.models.report import Report  # noqa: E402
from panoptes.pipeline.p6_report import render_markdown  # noqa: E402
from panoptes.pipeline.report_narrative import event_narrative, scene_context  # noqa: E402


def _profile(**overrides) -> VideoProfile:
    data = dict(
        video_id="car_into_truck_hood",
        path="eval/videos/car_into_truck_hood.mp4",
        n_frames=873,
        fps=29.0,
        width=1280,
        height=720,
    )
    data.update(overrides)
    return VideoProfile(**data)


def _event(*, rationale: str, quote: str = "", contradictions: list[str] | None = None) -> Event:
    return Event(
        event_id="evt_002",
        video_id="car_into_truck_hood",
        type=EventType.NEAR_MISS,
        severity=Severity.LOW,
        label=EventLabel.NEAR_MISS,
        t_start=17.71,
        t_end=24.71,
        t_contact_est=None,
        entities=[Entity(role="涉事目标", desc="右前方白色轿车")],
        evidence=Evidence(
            frames=["frames/f_0017_71s.jpg"],
            measurement=Measurement(
                method="template_match+phase_correlate+gap_scan",
                verdict=MeasurementVerdict.NEAR_MISS,
                gap_series=[135.0, 175.0, 224.0],
                gap_px_end=224.0,
                impact_detected=True,
                confidence=0.99,
            ),
            model_quotes=[quote or "模型描述：前车货车尾部间距急剧缩小。"],
        ),
        confidence=0.95,
        rationale=rationale,
        human_review=True,
        state=ConfirmationState.SUSPECTED,
        name_zh="险情",
        name_en="Near miss",
        guidance_zh="建议人工复核。",
        guidance_en="Recommend human review.",
        limitations=[],
        contradictions=contradictions or [],
    )


def _report(event: Event, profile: VideoProfile | None = None) -> Report:
    profile = profile or _profile()
    ledger = BudgetLedger(
        video_duration_s=profile.duration_s,
        max_calls_per_minute=40,
        max_input_tokens_per_minute=400_000,
    )
    return Report(
        lang="zh",
        profile=profile,
        plan=AnalysisPlan(window_s=5.0, stride_s=2.0, fps=10, width=640, budget_calls_est=14),
        events=[event],
        ledger=ledger,
        scenario_pack="traffic@1.0",
        generated_at="2026-10-20T13:24:30",
    )


def test_scene_context_is_evidence_bound_and_states_unknowns():
    event = _event(
        rationale=(
            "连续过程：自车在高速公路上匀速直行，右侧一辆白色轿车先并行后被超越；"
            "约15.5秒起白色物体从车内弹出并遮挡前挡风玻璃，车速由119km/h降至0。"
            "；测量结论：near_miss（终点间隙 224.0px）；窗口动态：本车与前方货车尾部间距急剧缩小。"
        ),
        quote="自车在高速公路上行驶，白色物体疑似气囊弹出并遮挡前挡风玻璃。",
    )
    scene = scene_context(_report(event), "zh")

    assert scene["scene_type"] == "道路交通"
    assert "未知" in scene["location"]
    assert "未提供" in scene["capture_time"]
    assert "前向车载视角" in scene["camera_view"]
    assert "疑似交通事故" in scene["overall"]


def test_scene_context_uses_video_metadata_when_present():
    event = _event(rationale="连续过程：车辆在车道内行驶。；测量结论：near_miss。")
    profile = _profile(capture_time="2026-10-20T12:00:00+08:00",
                       location_text="+31.2304,+121.4737")
    scene = scene_context(_report(event, profile), "zh")
    assert scene["capture_time"] == "2026-10-20T12:00:00+08:00"
    assert scene["location"] == "+31.2304,+121.4737"


def test_event_narrative_has_time_location_scene_surroundings_qualitative_quantitative():
    event = _event(
        rationale=(
            "连续过程：自车在高速公路上匀速直行，右侧白色轿车被超越。"
            "；测量结论：near_miss（方法 gap_scan，冲击转折 True，终点间隙 224.0px）"
            "；窗口动态：本车与前方货车尾部间距急剧缩小。"
        ),
        quote="约15.5秒起白色气囊弹出并遮挡前挡风玻璃，车速由119km/h降至0。",
    )
    narr = event_narrative(_report(event), event, "zh")

    assert "17.7–24.7s" not in narr["continuous"]  # 时间在模板层，不重复塞进正文
    assert "高速公路" in narr["continuous"]
    assert "前方货车" in narr["window"]
    assert "右前方白色轿车" in narr["location"]
    assert "具体地理位置未知" in narr["location"]
    assert "周边" in narr["surroundings"] or "涉事目标" in narr["surroundings"]
    assert "疑似碰撞/交通事故" in narr["qualitative"]
    assert "224.0 px" in narr["quantitative"]


def test_negated_contact_does_not_become_an_accident():
    event = _event(
        rationale=(
            "连续过程：自车全程沿高速同向直行，未发生接触，无碰撞。"
            "；测量结论：near_miss（终点间隙 100.8px）；窗口动态：白色轿车接近但未归零。"
        ),
        quote="全程正常行驶，未发生接触，无碰撞。",
    )
    report = _report(event)
    scene = scene_context(report, "zh")
    narr = event_narrative(report, event, "zh")

    assert "疑似交通事故" not in scene["overall"]
    assert "疑似碰撞" not in narr["qualitative"]
    assert "险情" in narr["qualitative"] and "待复核" in narr["qualitative"]


def test_markdown_report_contains_complete_narrative_sections():
    event = _event(
        rationale=(
            "连续过程：自车在高速公路上匀速直行，右侧一辆白色轿车被超越；"
            "约15.5秒起白色物体从车内弹出并遮挡前挡风玻璃，车速由119km/h降至0。"
            "；测量结论：near_miss（方法 gap_scan，终点间隙 224.0px）"
            "；窗口动态：本车与前方货车尾部间距急剧缩小。"
        ),
        quote="白色气囊弹出并遮挡前挡风玻璃，车速由119km/h降至0。",
        contradictions=["窗口描述称追尾碰撞，连续描述称白色物体弹出；按 P3 连续版优先。"],
    )
    md = render_markdown(_report(event), lang="zh")

    for section in (
        "报告基本信息", "拍摄时间", "地点", "场景类型", "摄像头视角",
        "场景概述", "综合判断", "时间与地点", "场景描述",
        "连续观察（全片时序复核）", "窗口观察（候选窗复核）", "周边情况",
        "定性分析", "定量分析", "原始判定理由",
    ):
        assert section in md, f"报告缺少叙述段落：{section}"
    assert "具体地理位置未知" in md
    assert "疑似交通事故/碰撞" in md
    assert "不构成任何责任认定" in md
