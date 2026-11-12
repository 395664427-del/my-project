"""T086：真实对话 trace → 分发影子层对比（只比较 level）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from panoptes.agent.loop import dispatch as dispatch_mod


def _module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "dispatch_compare.py"
    spec = importlib.util.spec_from_file_location("dispatch_compare", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_trace_without_routing_is_skipped() -> None:
    module = _module()
    result = module.compare_traces([{"tag": "x", "question": "hi", "payload": {}}])
    assert result["considered"] == 0
    assert result["skipped_without_routing"] == 1
    assert result["zero_level_diff"] is False


def test_context_preserves_video_count_and_level() -> None:
    module = _module()
    context = module.context_from_trace({
        "question": "这两段视频有没有关联？",
        "video_ids": ["v1", "v2"],
        "payload": {"routing": {"level": "A4"}, "requested_mode": "auto"},
    })
    assert context.video_count == 2
    plan = dispatch_mod.dispatch(context)
    assert plan.legacy_label == "A4"


def test_compare_counts_match_and_mismatch_category() -> None:
    module = _module()
    ok = module.compare_traces([{
        "tag": "ok", "question": "你好", "video_ids": [],
        "payload": {"routing": {"level": "A0"}, "requested_mode": "auto"},
    }])
    assert ok["matched"] == 1 and ok["zero_level_diff"] is True
    bad = module.compare_traces([{
        "tag": "bad", "question": "你好", "video_ids": [],
        "payload": {"routing": {"level": "A3"}, "requested_mode": "auto"},
    }])
    assert bad["matched"] == 0 and bad["zero_level_diff"] is False
    assert bad["rows"][0]["mismatch_category"]
