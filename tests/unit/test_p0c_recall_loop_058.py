"""058 P0-C 回归：recall_observation 死循环根治。

旧 bug：detect_window 等结构化观察无 prose → 不缓存，但 VWM 仍广告 obs_id->recall_observation
→ recall 恒 observation_not_found → 预算豁免下空转×138。
修复：结构化观察构造可回读摘要入缓存；同 obs_id 重复回读去重提示（仍 found，非错误环）。
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.session.runtime import SessionRuntimeAdapter  # noqa: E402


def _adapter() -> SessionRuntimeAdapter:
    a = object.__new__(SessionRuntimeAdapter)
    a._state_lock = threading.RLock()
    a._c0_observations = {}
    a._recall_seen = {}
    a._l0_candidate_windows = []
    a._ambiguity_hints = []
    a._zoom_call_count = 0
    return a


def _detect_obs(oid: str = "obs_detect_1") -> dict:
    return {"observation_id": oid, "source_id": "v1", "evidence": {"id": oid},
            "typed_payload": {"tool": "detect_window", "counts": {"person": 3, "car": 2},
                              "window": {"t_start": 10.0, "t_end": 14.0}}}


def _invoke(tool, oid: str) -> dict:
    raw = asyncio.run(tool.invoke({"observation_id": oid}))
    return json.loads(raw) if isinstance(raw, str) else raw


def test_structured_detect_observation_cached_and_recallable():
    a = _adapter()
    a._harvest_turn_signals({"tool": "detect_window"}, [_detect_obs()])
    assert "obs_detect_1" in a._c0_observations
    assert "person=3" in a._c0_observations["obs_detect_1"]["observation"]
    found = _invoke(a._make_recall_tool(), "obs_detect_1")
    assert found["found"] is True
    assert "person=3" in found["observation"]


def test_repeated_recall_dedup_note_not_error_loop():
    a = _adapter()
    a._harvest_turn_signals({"tool": "detect_window"}, [_detect_obs()])
    tool = a._make_recall_tool()
    found = {}
    for _ in range(3):
        found = _invoke(tool, "obs_detect_1")
        assert found["found"] is True  # 永不退化成 not_found 错误重试环
    assert found.get("deduplicated") is True
    assert found.get("hint")
