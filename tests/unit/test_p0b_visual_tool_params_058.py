"""058 P0-B 回归：视觉工具参数面对齐（根治 invocation_rejected×35）。

inspect_video_window 签名必须含 video_id/layout/adaptive_dedup（提示词教模型传它们，
旧签名缺参 + additionalProperties:false → 拒绝×35）；read_frame_text 必须含 video_id。
用 monkeypatch repo.get_video 提供假视频使视觉工具注册，不联网、不解码。
"""

from __future__ import annotations

import inspect as _inspect
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent import agent_runtime  # noqa: E402


def _tools(monkeypatch):
    fake_video = {"id": "v1", "rel_path": "x.mp4", "duration_s": 100.0,
                  "timebase_id": "tb1", "timebase_version": "v1", "content_hash": "h"}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: fake_video)
    settings = SimpleNamespace(
        agent_runtime="auto", agent_concurrency=2, var_dir="/tmp",
        agent_evidence_frames=12, agent_evidence_frames_max=48)
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=object(), settings=settings, tenant_id="t1", user_id="u1", lang="zh",
        context={"video_ids": ["v1"], "video_id": "v1"}, conversation_id="c1")
    scope.coverage = {}
    scope.coverage_cube = SimpleNamespace()
    resolved = SimpleNamespace(
        base_url="https://gw.example.com/v1", api_key="k", source="user",
        profile_id="p1", fast_model="m", strong_model="m", vision=True)
    return agent_runtime._make_tools(scope, "run_test", resolved, "m")  # noqa: SLF001


def _sig(tool):
    # openjiuwen 把原函数包成 LocalFunction；_func 是原函数，card.input_params 是模型见的 schema。
    return _inspect.signature(getattr(tool, "_func", tool))


def test_inspect_video_window_accepts_prompt_taught_params(monkeypatch):
    tools = _tools(monkeypatch)
    ivw = tools.get("inspect_video_window")
    assert ivw is not None, "inspect_video_window 应注册（有本人视频+视觉档案）"
    params = _sig(ivw).parameters
    for p in ("video_id", "layout", "adaptive_dedup"):
        assert p in params, f"inspect_video_window 缺参数 {p}（提示词教模型传它→会被拒绝）"
    # 模型实际看到的 schema 也必须含这些参数（additionalProperties:false 下才不被拒）
    input_params = getattr(getattr(ivw, "card", None), "input_params", None)
    if input_params is not None:
        blob = str(input_params)
        for p in ("video_id", "layout", "adaptive_dedup"):
            assert p in blob, f"schema input_params 缺 {p}"


def test_read_frame_text_has_video_id(monkeypatch):
    tools = _tools(monkeypatch)
    rft = tools.get("read_frame_text")
    assert rft is not None
    assert "video_id" in _sig(rft).parameters


def test_scan_video_segments_has_video_id(monkeypatch):
    tools = _tools(monkeypatch)
    svs = tools.get("scan_video_segments")
    assert svs is not None
    assert "video_id" in _sig(svs).parameters
