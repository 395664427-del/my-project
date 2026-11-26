"""T089：记忆版本——追加不覆盖、纠错保留旧版、摘要不可当证据。"""

from __future__ import annotations

from pathlib import Path

from panoptes.evidence import memory
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText
from panoptes.platform.db import Database


def _obs(db: Database) -> None:
    obs = evidence_store.make_observation(
        observation_id="obs_version", tenant_id="t1", user_id="u1",
        source_type="frame", source_id="v1:3.0", modality="visual",
        summary=LocalizedText(zh="接触发生在 3 秒", en="Contact at 3 s"),
        capability_id="vlm.frame_qa", version="1.0", score=0.8,
        start_s=3.0, end_s=3.0)
    evidence_store.create_observation(db, obs, video_id="v1")


def test_correction_appends_new_version_and_keeps_old(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _obs(db)
    first = memory.make_record(
        tenant_id="t1", user_id="u1", kind="semantic", video_id="v1",
        summary_zh="接触发生在 3 秒", summary_en="Contact at 3 s",
        evidence_ids=["obs_version"], label="answer")
    second = memory.make_record(
        tenant_id="t1", user_id="u1", kind="semantic", video_id="v1",
        summary_zh="更正：接触发生在 4 秒", summary_en="Correction: contact at 4 s",
        evidence_ids=["obs_version"], label="answer")
    memory.write_summary(db, first)
    memory.write_summary(db, second)
    rows = memory.list_summaries(db, "t1", "u1", video_id="v1")
    assert len(rows) == 2, "纠错必须追加，不得覆盖历史"
    texts = {row["content"]["summary"]["zh"] for row in rows}
    assert "接触发生在 3 秒" in texts
    assert "更正：接触发生在 4 秒" in texts


def test_summary_points_to_evidence_but_is_not_evidence(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _obs(db)
    record = memory.make_record(
        tenant_id="t1", user_id="u1", kind="semantic", video_id="v1",
        summary_zh="摘要", summary_en="summary", evidence_ids=["obs_version"])
    memory.write_summary(db, record)
    [row] = memory.list_summaries(db, "t1", "u1", video_id="v1")
    assert row["content"]["attributes"]["can_cite"] is False
    assert row["evidence_ids"] == ["obs_version"]
    assert evidence_store.get_observation(db, "t1", "u1", "obs_version") is not None


def test_claims_keep_history_after_state_change(tmp_path: Path) -> None:
    from panoptes.evidence.binder import fuse_claim

    db = Database(tmp_path / "t.db")
    _obs(db)
    obs = evidence_store.get_observation(db, "t1", "u1", "obs_version")
    from panoptes.evidence.task_binding import _as_observation

    claim, _limits = fuse_claim(
        claim_id="claim_old", tenant_id="t1", user_id="u1",
        statement=LocalizedText(zh="3 秒接触", en="contact at 3 s"),
        predicate="collision", value={"t": 3.0},
        support=[_as_observation(obs)] if obs else [])
    evidence_store.create_claim(db, claim, task_id="task1")
    updated = evidence_store.update_claim_state(
        db, "t1", "u1", "claim_old", "refuted", note="corrected")
    assert updated["state"] == "refuted"
    # 旧 Claim 仍然存在，引用不失效。
    assert evidence_store.get_claim(db, "t1", "u1", "claim_old") is not None
