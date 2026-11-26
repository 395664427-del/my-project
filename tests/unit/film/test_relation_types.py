"""040 FR-025 / T029：三类关系边（CO_OCCURS / SAME_SHOT / ADJACENT）。

三类边回答的是**不同问题**，所以各自的口径必须分别断言：

| 边 | 问题 | scene_id | 时间区间 | 权重 |
|---|---|---|---|---|
| `CO_OCCURS` | 在同一个叙事单元里？ | 共现场景 | 场景区间 | 共现场景数 |
| `SAME_SHOT` | 在同一个画面里？ | 镜头所属场景 | **镜头**区间 | 共同镜头数 |
| `ADJACENT` | 一前一后接力出现？ | 较晚场景 | 两场景并集 | 相邻出现次数 |

共同约束（与上一批修的证据门槛一致）：每张证据帧必须能按 `<var>/<path>` 落地；
落不了地就**不写边**并计入 skipped。`rel_type` 只允许三类，DDL 的 CHECK 是最后一道闸。
"""

from __future__ import annotations

import sqlite3

import pytest

from panoptes.film.build import (
    REL_TYPES,
    adjacent_rows,
    relation_rows,
    same_shot_rows,
)
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database


def _frame(tmp_path, name: str) -> str:
    """造一张能落地的"帧"，返回相对 `var/` 的存储路径。"""
    var = tmp_path / "var"
    path = var / "film" / "v1" / "frames" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xd9")
    return str(path.relative_to(var))


def _appearance(scene_id: str, character_id: str, moment: float) -> dict:
    return {"scene_id": scene_id, "character_id": character_id,
            "t_start": moment, "t_end": moment + 0.1, "evidence_frames": []}


# ---------------------------------------------------------------------------
# SAME_SHOT
# ---------------------------------------------------------------------------
def test_same_shot_counts_shared_shots_and_uses_shot_span(tmp_path):
    frame_root = tmp_path / "var" / "film"
    kf0 = _frame(tmp_path, "kf_00000.jpg")
    kf1 = _frame(tmp_path, "kf_00001.jpg")
    shots = [
        {"shot_index": 0, "t_start": 0.0, "t_end": 10.0, "scene_id": "sc1"},
        {"shot_index": 1, "t_start": 10.0, "t_end": 20.0, "scene_id": "sc2"},
    ]
    appearances = [
        _appearance("sc1", "cA", 5.0), _appearance("sc1", "cB", 6.0),
        _appearance("sc2", "cA", 15.0), _appearance("sc2", "cB", 16.0),
        _appearance("sc1", "cC", 7.0),   # 只和 A/B 各自同镜头，但 C 与谁都没凑成对
    ]

    rows, skipped = same_shot_rows(
        appearances, video_id="v1", shots=shots,
        shot_frames={0: [kf0], 1: [kf1]}, frame_root=frame_root)

    assert skipped == 0
    assert len(rows) == 3, "A-B 共同出现在两个镜头 = 一条边；A-C、B-C 各一条"
    pair = next(r for r in rows if {r["source_id"], r["target_id"]} == {"cA", "cB"})
    assert pair["rel_type"] == "SAME_SHOT"
    assert pair["weight"] == 2.0, "weight = 共同镜头数"
    assert pair["scene_id"] == "sc1", "scene_id 取最早共现镜头的所属场景"
    assert (pair["start_t"], pair["end_t"]) == (0.0, 10.0), "时间取**镜头**区间而非场景区间"
    assert pair["evidence_frames"] == [kf0]
    for frame in pair["evidence_frames"]:
        assert (tmp_path / "var" / frame).is_file()


def test_same_shot_skips_when_no_shot_frame_lands(tmp_path):
    frame_root = tmp_path / "var" / "film"
    shots = [{"shot_index": 0, "t_start": 0.0, "t_end": 10.0, "scene_id": "sc1"}]
    appearances = [_appearance("sc1", "cA", 5.0), _appearance("sc1", "cB", 6.0)]

    rows, skipped = same_shot_rows(
        appearances, video_id="v1", shots=shots, shot_frames={0: []},
        frame_root=frame_root)

    assert rows == [] and skipped == 1


def test_same_shot_ignores_shots_without_scene(tmp_path):
    frame_root = tmp_path / "var" / "film"
    kf = _frame(tmp_path, "kf_00000.jpg")
    shots = [{"shot_index": 0, "t_start": 0.0, "t_end": 10.0, "scene_id": ""}]
    rows, skipped = same_shot_rows(
        [_appearance("sc1", "cA", 5.0), _appearance("sc1", "cB", 6.0)],
        video_id="v1", shots=shots, shot_frames={0: [kf]}, frame_root=frame_root)

    assert rows == [] and skipped == 0, "没有场景归属的镜头不构成 SAME_SHOT 边"


# ---------------------------------------------------------------------------
# ADJACENT
# ---------------------------------------------------------------------------
def test_adjacent_uses_later_scene_and_union_span(tmp_path):
    frame_root = tmp_path / "var" / "film"
    fa = _frame(tmp_path, "scenes/sc1_00.jpg")
    fb = _frame(tmp_path, "scenes/sc2_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0)}
    appearances = [_appearance("sc1", "cA", 5.0), _appearance("sc2", "cB", 15.0)]

    rows, skipped = adjacent_rows(
        appearances, video_id="v1", scenes=scenes,
        scene_frames={"sc1": [fa], "sc2": [fb]}, frame_root=frame_root)

    assert skipped == 0 and len(rows) == 1
    row = rows[0]
    assert row["rel_type"] == "ADJACENT"
    assert row["scene_id"] == "sc2", "scene_id 取**较晚**那个场景"
    assert (row["start_t"], row["end_t"]) == (0.0, 20.0), "时间取两场景并集"
    assert row["weight"] == 1.0
    assert len(row["evidence_frames"]) == 2, "两个场景各一张"
    for frame in row["evidence_frames"]:
        assert (tmp_path / "var" / frame).is_file()


def test_adjacent_excludes_pairs_that_share_a_scene(tmp_path):
    frame_root = tmp_path / "var" / "film"
    fa = _frame(tmp_path, "scenes/sc1_00.jpg")
    fb = _frame(tmp_path, "scenes/sc2_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0)}
    appearances = [
        _appearance("sc1", "cA", 5.0),
        _appearance("sc2", "cA", 15.0),   # A 也在 sc2
        _appearance("sc2", "cB", 16.0),   # A-B 有共现场景
    ]

    rows, _ = adjacent_rows(
        appearances, video_id="v1", scenes=scenes,
        scene_frames={"sc1": [fa], "sc2": [fb]}, frame_root=frame_root)

    assert rows == [], "有共现场景的关系归 CO_OCCURS，不重复出 ADJACENT"


def test_adjacent_is_by_sorted_position_not_scene_id_number(tmp_path):
    """相邻 = 排序后的位置差 1；编号跳号（sc1 → sc9）不影响判定。"""
    frame_root = tmp_path / "var" / "film"
    fa = _frame(tmp_path, "scenes/sc1_00.jpg")
    fb = _frame(tmp_path, "scenes/sc9_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc9": (10.0, 20.0)}
    appearances = [_appearance("sc1", "cA", 5.0), _appearance("sc9", "cB", 15.0)]

    rows, _ = adjacent_rows(
        appearances, video_id="v1", scenes=scenes,
        scene_frames={"sc1": [fa], "sc9": [fb]}, frame_root=frame_root)

    assert len(rows) == 1 and rows[0]["scene_id"] == "sc9"


def test_adjacent_not_created_for_non_neighbour_scenes(tmp_path):
    frame_root = tmp_path / "var" / "film"
    fa = _frame(tmp_path, "scenes/sc1_00.jpg")
    fd = _frame(tmp_path, "scenes/sc4_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0),
              "sc3": (20.0, 30.0), "sc4": (30.0, 40.0)}
    appearances = [_appearance("sc1", "cA", 5.0), _appearance("sc4", "cB", 35.0)]

    rows, _ = adjacent_rows(
        appearances, video_id="v1", scenes=scenes,
        scene_frames={"sc1": [fa], "sc4": [fd]}, frame_root=frame_root)

    assert rows == [], "位置差 3 不是相邻"


def test_adjacent_skips_when_one_side_has_no_landable_frame(tmp_path):
    frame_root = tmp_path / "var" / "film"
    fa = _frame(tmp_path, "scenes/sc1_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0)}
    appearances = [_appearance("sc1", "cA", 5.0), _appearance("sc2", "cB", 15.0)]

    rows, skipped = adjacent_rows(
        appearances, video_id="v1", scenes=scenes,
        scene_frames={"sc1": [fa], "sc2": []}, frame_root=frame_root)

    assert rows == [] and skipped == 1, "缺一边证据就不写边（各取一张是硬要求）"


# ---------------------------------------------------------------------------
# 三类一起：顺序稳定 + 计数
# ---------------------------------------------------------------------------
def test_relation_rows_returns_three_types_in_stable_order(tmp_path):
    frame_root = tmp_path / "var" / "film"
    kf0 = _frame(tmp_path, "kf_00000.jpg")
    kf1 = _frame(tmp_path, "kf_00001.jpg")
    sc1 = _frame(tmp_path, "scenes/sc1_00.jpg")
    sc2 = _frame(tmp_path, "scenes/sc2_00.jpg")
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0)}
    shots = [
        {"shot_index": 0, "t_start": 0.0, "t_end": 10.0, "scene_id": "sc1"},
        {"shot_index": 1, "t_start": 10.0, "t_end": 20.0, "scene_id": "sc2"},
    ]
    appearances = [
        _appearance("sc1", "cA", 5.0), _appearance("sc1", "cB", 6.0),   # 共现 + 同镜头
        _appearance("sc1", "cC", 7.0),                                  # 仅同镜头（与 A/B）
        _appearance("sc2", "cD", 15.0),                                 # 只出现在 sc2 → 与 sc1 的人相邻
    ]

    rows, skipped = relation_rows(
        appearances, video_id="v1", scenes=scenes, shots=shots,
        scene_frames={"sc1": [sc1], "sc2": [sc2]},
        shot_frames={0: [kf0], 1: [kf1]}, frame_root=frame_root)

    order = [row["rel_type"] for row in rows]
    assert order == sorted(order, key=REL_TYPES.index), "顺序固定：CO_OCCURS → SAME_SHOT → ADJACENT"
    assert set(order) == set(REL_TYPES), f"三类都该出现，实际 {order}"
    assert all(row["evidence_frames"] for row in rows), "每条边都必须有证据"
    assert skipped["total"] == sum(
        skipped[key] for key in ("co_occurs", "same_shot", "adjacent"))


def test_relation_rows_without_evidence_writes_nothing(tmp_path):
    frame_root = tmp_path / "var" / "film"
    scenes = {"sc1": (0.0, 10.0), "sc2": (10.0, 20.0)}
    shots = [{"shot_index": 0, "t_start": 0.0, "t_end": 10.0, "scene_id": "sc1"}]
    appearances = [
        _appearance("sc1", "cA", 5.0), _appearance("sc1", "cB", 6.0),
        _appearance("sc2", "cC", 15.0), _appearance("sc2", "cD", 16.0),
    ]

    rows, skipped = relation_rows(
        appearances, video_id="v1", scenes=scenes, shots=shots,
        scene_frames={"sc1": [], "sc2": []}, shot_frames={0: []},
        frame_root=frame_root)

    assert rows == []
    # 无帧时：两个共现对（sc1 的 A-B、sc2 的 C-D）、一个同镜头对（A-B）、
    # 四个相邻角色对（sc1 × sc2 两两组合）都应被拒绝且分别计数
    assert skipped["co_occurs"] == 2
    assert skipped["same_shot"] == 1
    assert skipped["adjacent"] == 4
    assert skipped["total"] == 7


# ---------------------------------------------------------------------------
# DDL 是最后一道闸
# ---------------------------------------------------------------------------
def test_ddl_rejects_rel_type_outside_the_three(tmp_path):
    store = FilmStore(Database(tmp_path / "rel.db"), tenant_id="t1", user_id="u1")
    with pytest.raises(sqlite3.IntegrityError):
        store.replace_relations("v1", [{
            "scene_id": "sc1", "start_t": 0.0, "end_t": 1.0,
            "source_id": "cA", "source_type": "Character",
            "target_id": "cB", "target_type": "Character",
            "rel_type": "PARENT_CHILD", "weight": 1.0, "evidence_frames": ["x.jpg"],
        }])
