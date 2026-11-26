"""T020：记忆读模型——摘要不可当证据、负记忆必须带覆盖、过期负记忆标 stale。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.evidence import memory
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText
from panoptes.platform.db import Database
from panoptes.retrieval import segment_repo


def _observation(db: Database, obs_id: str = "obs_aaaa", start: float = 3.0) -> None:
    obs = evidence_store.make_observation(
        observation_id=obs_id, tenant_id="t1", user_id="u1",
        source_type="frame", source_id=f"v1:{start}", modality="visual",
        summary=LocalizedText(zh="白色面包车与电动车接触",
                              en="A white van contacts the two-wheeler"),
        capability_id="vlm.frame_qa", version="1.0", score=0.8,
        start_s=start, end_s=start,
    )
    evidence_store.create_observation(db, obs, video_id="v1")


def _coverage(index_version: str = "free_segment_v1") -> dict:
    return {
        "scanned_ranges": [{"start_s": 0.0, "end_s": 30.0, "mode": "fine"}],
        "unscanned_ranges": [],
        "sampling": {"method": "full_scan", "fps": 1.0, "max_frames": 30},
        "index_version": index_version,
    }


def test_semantic_record_requires_evidence() -> None:
    with pytest.raises(memory.MemoryError):
        memory.make_record(tenant_id="t1", user_id="u1", kind="semantic",
                           video_id="v1", summary_zh="发生了碰撞",
                           summary_en="A collision occurred")


def test_negative_record_requires_coverage() -> None:
    with pytest.raises(memory.MemoryError):
        memory.make_record(tenant_id="t1", user_id="u1", kind="negative",
                           video_id="v1", summary_zh="没有警车",
                           summary_en="No police vehicle")


def test_summary_is_not_citable(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _observation(db)
    record = memory.make_record(
        tenant_id="t1", user_id="u1", kind="semantic", video_id="v1",
        summary_zh="接触发生在 3 秒", summary_en="Contact at 3 s",
        evidence_ids=["obs_aaaa"],
        scope_time={"start_s": 2.0, "end_s": 4.0})
    memory.write_summary(db, record)
    [stored] = memory.list_summaries(db, "t1", "u1", video_id="v1")
    assert stored["content"]["attributes"]["can_cite"] is False
    assert stored["evidence_ids"] == ["obs_aaaa"]
    # 摘要可以复用，但可引用的是它指向的 Observation，而不是摘要自己。
    assert "obs_aaaa" not in stored["record_id"]


def test_negative_finding_is_kept_with_coverage(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[{"segment_id": "seg_a", "level": "segment", "t_start": 0.0,
                   "t_end": 30.0, "method": "free_segment_v1",
                   "version": "free_segment_v1"}])
    record = memory.make_record(
        tenant_id="t1", user_id="u1", kind="negative", video_id="v1",
        summary_zh="全片没有出现警车", summary_en="No police vehicle appears",
        coverage=_coverage(), scope_time={"start_s": 0.0, "end_s": 30.0})
    memory.write_negative(db, record)
    [stored] = memory.list_negative_findings(db, "t1", "u1", video_id="v1")
    assert stored["kind"] == "negative"
    assert stored["coverage"]["index_version"] == "free_segment_v1"
    assert stored["record_id"].startswith("mem_")


def test_stale_negative_finding_is_marked(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[{"segment_id": "seg_a", "level": "segment", "t_start": 0.0,
                   "t_end": 30.0, "method": "free_segment_v1",
                   "version": "free_segment_v2"}])
    record = memory.make_record(
        tenant_id="t1", user_id="u1", kind="negative", video_id="v1",
        summary_zh="全片没有出现警车", summary_en="No police vehicle appears",
        coverage=_coverage("free_segment_v1"),
        scope_time={"start_s": 0.0, "end_s": 30.0})
    memory.write_negative(db, record)
    recalled = memory.recall(db, "t1", "u1", video_id="v1", question="有没有警车")
    negatives = [r for r in recalled if r["kind"] == "negative"]
    assert negatives and negatives[0]["stale"] is True


def test_recall_merges_episodic_and_semantic(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _observation(db, start=3.0)
    summary = memory.make_record(
        tenant_id="t1", user_id="u1", kind="semantic", video_id="v1",
        summary_zh="白色面包车与电动车接触", summary_en="White van contacts two-wheeler",
        evidence_ids=["obs_aaaa"])
    memory.write_summary(db, summary)
    records = memory.recall(db, "t1", "u1", video_id="v1", question="白色面包车")
    kinds = {r["kind"] for r in records}
    assert {"episodic", "semantic"} <= kinds
    # 跨租户不可见。
    assert memory.recall(db, "t2", "u1", video_id="v1", question="白色面包车") == []
