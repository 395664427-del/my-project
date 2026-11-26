"""索引复用：有索引不重解码；重解码必须带理由与实测耗时。"""

from __future__ import annotations

from panoptes.agent.superpod.graph import TaskNode
from panoptes.agent.superpod.workers.base import WorkerContext
from panoptes.agent.superpod.workers.index_reuse import IndexReuseWorker


def _node():
    return TaskNode(node_id="index_reuse:video", kind="index_reuse", scope_kind="video",
                    scope={"t0": 0.0, "t1": 60.0})


def _ctx(manifest=None):
    return WorkerContext(run_id="spr_abcdef", media_path="clip.mp4", duration_s=60.0,
                         fps=25.0, width=320, height=240, index_manifest=manifest)


def _level(result):
    return (result["observations"][0]["payload"] or {}).get("level")


def test_no_manifest_is_off_with_reason():
    result = IndexReuseWorker().run(_node(), _ctx())
    assert result["status"] == "ok"
    assert _level(result) == "off"
    assert result["observations"][0]["payload"]["reason"] == "no_index_manifest"
    assert result["cost"]["calls"] == 0


def test_full_manifest_is_reuse():
    manifest = {"index_version": "seg_v3", "duration_s": 60.0,
                "segments": [{"t0": 0, "t1": 30}, {"t0": 30, "t1": 60}], "frames": 120}
    result = IndexReuseWorker().run(_node(), _ctx(manifest))
    assert _level(result) == "reuse"
    assert result["observations"][0]["payload"]["source_index_version"] == "seg_v3"


def test_partial_manifest_is_partial():
    manifest = {"index_version": "seg_v3", "segments": [{"t0": 0, "t1": 20}], "frames": 40}
    assert _level(IndexReuseWorker().run(_node(), _ctx(manifest))) == "partial"


def test_stale_manifest_is_off_not_reuse():
    manifest = {"index_version": "seg_v2", "stale": True,
                "segments": [{"t0": 0, "t1": 60}], "frames": 120}
    result = IndexReuseWorker().run(_node(), _ctx(manifest))
    assert _level(result) == "off"
    assert result["observations"][0]["payload"]["reason"] == "index_stale"
