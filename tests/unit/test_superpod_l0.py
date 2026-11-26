"""L0：全片覆盖 100%、零模型调用、预算=1 时仍先跑完。"""

from __future__ import annotations

import pytest

from panoptes.agent.superpod.graph import TaskNode
from panoptes.agent.superpod.workers.base import WorkerContext
from panoptes.agent.superpod.workers.l0 import L0Worker
from panoptes.agent.superpod.workers.registry import default_registry
from panoptes.media.probe import probe
from support import make_video


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("sp_l0") / "clip.mp4"
    try:
        make_video(path, seconds=6.0)
    except Exception as exc:  # noqa: BLE001 - 无 ffmpeg 时跳过而不是伪造
        pytest.skip(f"ffmpeg 不可用：{exc}")
    return str(path)


def _ctx(path: str) -> WorkerContext:
    profile = probe(path, count_frames=True)
    return WorkerContext(run_id="spr_abcdef", media_path=path,
                         duration_s=profile.duration_s, fps=profile.fps,
                         width=profile.width, height=profile.height)


def test_l0_covers_whole_duration_with_zero_calls(video):
    ctx = _ctx(video)
    node = TaskNode(node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
                    scope={"t0": 0.0, "t1": round(ctx.duration_s, 3)})
    result = L0Worker().run(node, ctx)
    assert result["status"] == "ok"
    assert result["cost"]["calls"] == 0
    assert result["cost"]["amount"] == 0.0
    assert result["source_frames"]
    assert min(result["source_frames"]) == 0.0
    assert max(result["source_frames"]) >= ctx.duration_s - 2.0
    assert any(obs["kind"] == "activity" for obs in result["observations"])


def test_l0_registered_and_deterministic():
    registry = default_registry()
    spec = registry.spec("perception.l0_scan")
    assert spec.deterministic and spec.cost_tier == "free"
    assert registry.get("perception.l0_scan")


def test_l0_missing_file_is_unavailable_not_not_found(tmp_path):
    ctx = WorkerContext(run_id="spr_abcdef", media_path=str(tmp_path / "missing.mp4"),
                        duration_s=4.0, fps=10.0, width=320, height=240)
    node = TaskNode(node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
                    scope={"t0": 0.0, "t1": 4.0})
    result = L0Worker().run(node, ctx)
    assert result["status"] == "unavailable"
    assert result["claims"] == []
    assert result["notes_zh"] and result["notes_en"]
