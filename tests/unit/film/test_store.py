"""040 T007 / FR-045 / SC-014：仓储的租户隔离与不变量。

这组断言的对手不是"写错 SQL"，而是**悄悄少一个条件**：
`WHERE tenant_id = ? AND user_id = ?` 里少写一截，功能测试照样全绿，
只有跨用户数据串台时才暴露。所以这里逐条验证"别人看不见"，
并且要求"看不见"与"不存在"**同形**——不能靠 404 反推记录是否存在。
"""

from __future__ import annotations

import pytest

from panoptes.film.store import FilmStore
from panoptes.platform.db import Database


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "store.db")


@pytest.fixture()
def store(db):
    return FilmStore(db, tenant_id="tenant_a", user_id="user_1")


def _shots(*spans):
    return [
        {"shot_id": f"sh{i}", "t_start": a, "t_end": b, "method": "ffmpeg-scene",
         "confidence": 0.5, "scene_id": ""}
        for i, (a, b) in enumerate(spans)
    ]


def test_empty_owner_is_rejected_loudly(db):
    for kwargs in ({"tenant_id": "", "user_id": "u"}, {"tenant_id": "t", "user_id": " "}):
        with pytest.raises(ValueError):
            FilmStore(db, **kwargs)


def test_shots_round_trip_and_replace(store):
    assert store.replace_shots("v1", _shots((0, 2), (2, 5))) == 2
    assert [s["t_start"] for s in store.list_shots("v1")] == [0, 2]
    # 重跑只该剩新的两段，不得留幽灵行
    store.replace_shots("v1", _shots((0, 1), (1, 3), (3, 4)))
    assert len(store.list_shots("v1")) == 3


def test_unprocessed_shots_are_addressable(store):
    store.replace_shots("v1", _shots((0, 2), (2, 5)))
    store.replace_scenes("v1", [{
        "scene_id": "sc1", "t_start": 0, "t_end": 2, "card_status": "ok",
        "place_text_zh": "乡路", "place_text_en": "country road",
        "action_zh": "两人并行", "action_en": "two people walking",
    }])
    # 只把第一段归属到场景
    with store.db.tx() as cur:
        cur.execute(
            "UPDATE film_shots SET scene_id = 'sc1' WHERE tenant_id = ? AND user_id = ?"
            " AND shot_id = 'sh0'", (store.tenant_id, store.user_id))
    unprocessed = store.list_shots("v1", unprocessed_only=True)
    assert [s["shot_id"] for s in unprocessed] == ["sh1"]
    counts = store.coverage_counts("v1")
    assert counts["shots_total"] == 2
    assert counts["shots_attributed"] == 1
    assert counts["shots_unprocessed"] == 1
    # FR-031 不变量：attributed + unprocessed = total（不是"三者之和"）
    assert counts["shots_attributed"] + counts["shots_unprocessed"] == counts["shots_total"]


def test_cross_tenant_is_indistinguishable_from_missing(db):
    """A 看不见 B 的东西，且无法从返回值区分"没有"与"不是你的"。"""
    mine = FilmStore(db, tenant_id="tenant_a", user_id="user_1")
    other = FilmStore(db, tenant_id="tenant_b", user_id="user_2")
    mine.replace_scenes("v1", [{
        "scene_id": "sc1", "t_start": 0, "t_end": 2, "card_status": "ok",
    }])
    mine.upsert_index(index_id="ix1", video_id="v1", fingerprint="f", status="ready")

    assert other.list_scenes("v1") == []
    assert other.get_scene("sc1") is None          # 同形于"不存在"
    assert other.get_index("v1") is None
    assert other.list_indexes() == []
    # 同租户不同用户也不可见
    sibling = FilmStore(db, tenant_id="tenant_a", user_id="user_2")
    assert sibling.get_scene("sc1") is None


def test_json_columns_round_trip(store):
    store.replace_scenes("v1", [{
        "scene_id": "sc1", "t_start": 0, "t_end": 2, "card_status": "ok",
        "evidence_frames": ["f_000001.jpg", "f_000002.jpg"],
        "merge_reasons": [{"reason": "adjacent_shot_similarity", "score": 0.91}],
    }])
    scene = store.get_scene("sc1")
    assert scene["evidence_frames"] == ["f_000001.jpg", "f_000002.jpg"]
    assert scene["merge_reasons"][0]["score"] == 0.91


def test_broken_json_degrades_to_empty_not_crash(store):
    """历史行 JSON 坏了不许抛；也不许说成"没有证据"以外的意思。"""
    store.replace_scenes("v1", [{
        "scene_id": "sc1", "t_start": 0, "t_end": 2, "card_status": "ok"}])
    with store.db.tx() as cur:
        cur.execute(
            "UPDATE film_scenes SET evidence_frames = '{not json' WHERE scene_id = 'sc1'")
    scene = store.get_scene("sc1")
    assert scene["evidence_frames"] == []


def test_relations_only_three_types_and_ordered_by_weight(store):
    store.replace_relations("v1", [
        {"rel_type": "CO_OCCURS", "source_id": "c1", "target_id": "c2",
         "weight": 3.0, "evidence_frames": ["f1"]},
        {"rel_type": "SAME_SHOT", "source_id": "c1", "target_id": "c2",
         "weight": 9.0, "evidence_frames": ["f2"]},
    ])
    rows = store.list_relations("v1")
    assert [r["weight"] for r in rows] == [9.0, 3.0]
    assert store.list_relations("v1", rel_type="CO_OCCURS")[0]["weight"] == 3.0
    with pytest.raises(Exception):  # noqa: B017 - 由 DDL CHECK 拦住
        store.replace_relations("v1", [
            {"rel_type": "KINSHIP", "source_id": "c1", "target_id": "c2", "weight": 1.0}])


def test_characters_and_appearances_round_trip(store):
    store.replace_characters("v1", [{
        "character_id": "ch1", "label_zh": "角色01 · 深色长袍", "label_en": "Character 01 · dark robe",
        "naming_source": "descriptive", "appearance_desc": {"color": "dark"},
        "centroid": [0.1, 0.2], "possible_same_person": [{"candidate_id": "ch2",
                                                          "similarity": 0.81,
                                                          "desc_compat": 0.55}],
    }])
    character = store.get_character("ch1")
    assert character["appearance_desc"] == {"color": "dark"}
    assert character["possible_same_person"][0]["desc_compat"] == 0.55

    store.replace_appearances("v1", [{
        "appearance_id": "ap1", "scene_id": "sc1", "character_id": "ch1",
        "t_start": 1.0, "t_end": 4.0, "visibility": "visible", "confidence": 0.7,
        "candidate_ids": ["ch2"], "evidence_frames": ["f3"],
    }, {
        "appearance_id": "ap2", "scene_id": "sc1", "character_id": "",
        "t_start": 5.0, "t_end": 6.0, "visibility": "unrecognized", "confidence": 0.2,
    }])
    assert len(store.list_appearances("v1")) == 2
    assert [a["appearance_id"] for a in store.list_appearances("v1", character_id="ch1")] == ["ap1"]


def test_index_upsert_is_single_row_per_video(store):
    store.upsert_index(index_id="ix1", video_id="v1", fingerprint="f1", status="building")
    store.upsert_index(index_id="ix1", video_id="v1", fingerprint="f2", status="ready",
                       coverage={"shots_total": 10}, cost={"measured": {"token": 0}})
    rows = store.list_indexes()
    assert len(rows) == 1
    assert rows[0]["fingerprint"] == "f2"
    assert rows[0]["status"] == "ready"
    assert rows[0]["coverage_json"]["shots_total"] == 10
