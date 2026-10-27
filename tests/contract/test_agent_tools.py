"""T011：`get_task_events` 的工具输出必须能被 `inspect_evidence_frame` 消费。

历史缺陷：工具描述让模型“从 get_task_events 的 frames 里拿帧名”，但输出里既没有
`frames`，也没有 `t_contact_est`——模型只能猜窗口，引用落不到接触帧。
"""

from __future__ import annotations

from panoptes.agent.agent_runtime import task_event_payload
from panoptes.agent.harness.specs import TOOL_SPECS


def test_payload_keeps_frames_and_contact_time() -> None:
    cards = [{
        "event_id": "ev1", "name_zh": "碰撞", "name_en": "Collision",
        "window": {"start_s": 1.0, "end_s": 4.5},
        "t_start": 1.0, "t_end": 4.5, "t_contact_est": 3.2,
        "severity": "high", "confidence": 0.8, "state": "confirmed",
        "evidence_complete": True, "suspected": False,
        "rationale": "接触测量有效", "guidance_zh": "复核", "guidance_en": "Review",
        "limitations": [], "entities": [{"role": "car", "desc": "白色 MPV"}],
        "measurement": {"verdict": "collision"},
        "frames": ["f_0003_20s.jpg", "f_0004_50s.jpg"],
    }]
    [event] = task_event_payload(cards)
    assert event["t_contact_est"] == 3.2
    assert event["frames"] == ["f_0003_20s.jpg", "f_0004_50s.jpg"]
    assert event["measurement"]["verdict"] == "collision"


def test_payload_truncates_long_frame_lists() -> None:
    event = task_event_payload([{"event_id": "ev1",
                                 "frames": ["f_0001_00s.jpg"] * 10}])[0]
    assert len(event["frames"]) == 8


def test_tool_spec_and_payload_agree_on_parameter_name() -> None:
    spec = TOOL_SPECS["get_task_events"]
    assert "frame" in TOOL_SPECS["inspect_evidence_frame"].description
    assert "get_task_events" in TOOL_SPECS["inspect_evidence_frame"].description
    assert "events" in spec.description
