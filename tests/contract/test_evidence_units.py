"""T151 / FR-117：问题级证据单元（同题先查、写入幂等、缺出处不落库）。"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from panoptes.agent.loop import evidence_units as eu
from panoptes.platform import migrations
from panoptes.platform.db import Database

REPO = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO / "specs/033-agent-capability-system/contracts"
                     / "evidence-unit.json").read_text(encoding="utf-8"))


def _fingerprint(**overrides):
    value = {
        "content_sha256": "01" * 32,
        "timebase": "decoded-v1",
        "index_generation": "gen_v1",
        "criteria": "criteria-v1",
        "model": "m1",
        "tools": "toolpack-v1",
        "prompt": "synthesize@1",
    }
    value.update(overrides)
    return value


@pytest.fixture()
def db(tmp_path):
    database = Database(str(tmp_path / "evidence.db"))
    migrations.apply(database)
    return database


def _unit(**overrides):
    params = dict(
        unit_id="eu_unit0001", question="这段视频里有几个人？", lang="zh",
        t_start=0.0, t_end=10.0, parent_segment_id="seg_001",
        method="count_instances", valid=True, reason="", status="match",
        evidence_frames=[{"t": 1.0, "ref": "frames/1.jpg"},
                         {"t": 2.0, "ref": "frames/2.jpg"}],
        answer_zh="窗口内观察到 2 个实例", answer_en="observed 2 instances",
        answer_kind="count", investigation_id="inv_abc123",
        acceptance_policy_ref="policy/standard@1", approval_status="approved",
        evidence_ids=["obs_1"], fingerprint=_fingerprint(),
    )
    params.update(overrides)
    return eu.build_unit(**params)


def test_valid_unit_matches_the_contract() -> None:
    unit = _unit()
    jsonschema.validate(unit, SCHEMA)
    assert unit["unit_id"].startswith("eu_")
    assert unit["question"]["hash"] == eu.question_hash("这段视频里有几个人？")


def test_question_normalization_ignores_punctuation_and_case() -> None:
    assert eu.normalize_question("  This  Video? ") == "this video"
    assert eu.question_hash("这段视频里有几个人？") == eu.question_hash("这段视频里有几个人")


@pytest.mark.parametrize("overrides", [
    {"evidence_ids": []},                 # 缺出处不得落库
    {"investigation_id": ""},             # 缺勘查 id
    {"evidence_frames": []},              # 没有证据帧
    {"t_end": 0.0},                       # 空窗口
    {"status": "done"},                   # 非法三态
    {"answer_kind": "guess"},             # 非法回答类型
])
def test_invalid_units_are_rejected(overrides) -> None:
    with pytest.raises(ValueError):
        _unit(**overrides)


def test_store_is_idempotent_and_does_not_overwrite(db) -> None:
    unit = _unit()
    first = eu.store(db, unit, tenant_id="t1", user_id="u1", video_id="v1")
    second = eu.store(db, unit, tenant_id="t1", user_id="u1", video_id="v1")
    assert first["stored"] is True
    assert second["stored"] is False and second["reason"] == "duplicate"
    assert eu.count(db, tenant_id="t1", user_id="u1") == 1


def test_lookup_hits_normalized_question_and_is_tenant_scoped(db) -> None:
    eu.store(db, _unit(), tenant_id="t1", user_id="u1", video_id="v1")
    hit = eu.lookup(db, tenant_id="t1", user_id="u1", video_id="v1",
                    question="这段视频里有几个人", t_start=0, t_end=10,
                    method="count_instances", fingerprint=_fingerprint())
    assert hit and hit["status"] == "match"
    assert hit["unit"]["answer"]["kind"] == "count"
    assert eu.lookup(db, tenant_id="t2", user_id="u1", video_id="v1",
                     question="这段视频里有几个人") is None
    assert eu.lookup(db, tenant_id="t1", user_id="u2", video_id="v1",
                     question="这段视频里有几个人") is None


def test_lookup_reports_mismatch_for_other_method_or_window(db) -> None:
    eu.store(db, _unit(t_start=0, t_end=10), tenant_id="t1", user_id="u1", video_id="v1")
    method = eu.lookup(db, tenant_id="t1", user_id="u1", video_id="v1",
                       question="这段视频里有几个人？", method="scan")
    assert method["status"] == "mismatch"
    window = eu.lookup(db, tenant_id="t1", user_id="u1", video_id="v1",
                       question="这段视频里有几个人？", t_start=20, t_end=30)
    assert window["status"] == "mismatch"


def test_fingerprint_change_marks_the_unit_stale(db) -> None:
    eu.store(db, _unit(), tenant_id="t1", user_id="u1", video_id="v1")
    hit = eu.lookup(db, tenant_id="t1", user_id="u1", video_id="v1",
                    question="这段视频里有几个人？", fingerprint=_fingerprint(index_generation="gen_v2"))
    assert hit["status"] == "stale" and hit["reason"] == "fingerprint_changed"
    again = eu.lookup(db, tenant_id="t1", user_id="u1", video_id="v1",
                      question="这段视频里有几个人？", fingerprint=_fingerprint(index_generation="gen_v2"))
    assert again["unit"]["status"] == "stale"


def test_mark_stale_records_the_reason(db) -> None:
    unit = _unit()
    eu.store(db, unit, tenant_id="t1", user_id="u1", video_id="v1")
    assert eu.mark_stale(db, unit["unit_id"], tenant_id="t1", user_id="u1",
                         reason="index_rebuilt") is True
    row = db.one("SELECT status, validity_json FROM evidence_units WHERE unit_id = ?",
                 (unit["unit_id"],))
    assert row["status"] == "stale"
    assert json.loads(row["validity_json"])["reason"] == "index_rebuilt"
