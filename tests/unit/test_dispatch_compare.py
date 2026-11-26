"""T086 shadow comparison is diagnostic: dispatch no longer routes, so it cannot
claim a zero-level match with runtime routing.  Mismatches are still classified."""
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


def test_context_preserves_video_count_but_selector_has_no_execution_effect() -> None:
    module = _module()
    context = module.context_from_trace({
        "question": "这两段视频有没有关联？",
        "video_ids": ["v1", "v2"],
        "payload": {"routing": {"level": "A4"}, "requested_mode": "auto"},
    })
    assert context.video_count == 2
    plan = dispatch_mod.dispatch(context)
    assert plan.legacy_label == "A4"
    assert plan.ops == ()


def test_compare_reports_a_mismatch_instead_of_fabricating_zero_diff() -> None:
    module = _module()
    result = module.compare_traces([
        {"tag": "no_video_a0", "question": "你好", "video_ids": [],
         "payload": {"routing": {"level": "A0"}, "requested_mode": "auto"}},
        {"tag": "one_video_a2", "question": "第 5 秒画面里有什么？", "video_ids": ["v1"],
         "payload": {"routing": {"level": "A2"}, "requested_mode": "auto"}},
    ])
    assert result["considered"] == 2
    assert result["matched"] == 1
    assert result["zero_level_diff"] is False
    mismatch = next(row for row in result["rows"] if not row["match"])
    assert mismatch["tag"] == "no_video_a0"
    assert mismatch["mismatch_category"]
