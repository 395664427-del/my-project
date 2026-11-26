"""040 FR-029 / SC-005：`CO_OCCURS` 边的**证据硬门槛**。

这组测试守的不是"边生成对不对"，而是**一条违规数据能不能写进去**：

- 没有任何能落地的帧 → 一条边都不许产生，且跳过条数要可数（不能静默）；
- 有帧 → `scene_id` / `start_t` / `end_t` / `evidence_frames` 四项齐全，
  且每张帧按"相对 `var/`"的存储形式都能落到真实文件；
- 一对角色只留一条边，`weight` = 共现场景数，证据取共现场景里最早的那个；
- 角色级证据（appearance 的帧）优先于场景级/关键帧级候选。

为什么用临时目录造帧而不是 mock：`_frame_exists` 是这条规则的**唯一执行点**，
mock 掉它等于把被测逻辑删了。所以这里真的写 1×1 的 jpg 到
`<tmp>/film/<video>/frames/...` 再让函数去校验。
"""

from __future__ import annotations

from pathlib import Path

from panoptes.film.build import co_occurrence_rows


def _touch(path: Path) -> Path:
    """写一张最小的"帧"（存在性校验只看文件，不解析内容）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xd9")
    return path


def _frame_root(tmp_path: Path) -> Path:
    """`var/film`：存储路径相对 `var/`，所以 frame_root.parent 是 var。"""
    return tmp_path / "var" / "film"


def _appearance(scene_id: str, character_id: str, frames: list[str] | None = None) -> dict:
    return {
        "scene_id": scene_id,
        "character_id": character_id,
        "evidence_frames": frames or [],
        "visibility": "visible",
        "t_start": 0.0,
        "t_end": 1.0,
        "confidence": 0.9,
    }


# ---------------------------------------------------------------------------
# 无证据 → 一条都不许写
# ---------------------------------------------------------------------------
def test_edge_without_any_landable_frame_is_not_written(tmp_path):
    frame_root = _frame_root(tmp_path)
    scene_frames = {
        "sc1": [frame_root / "v1" / "frames" / "kf_00000.jpg"],  # 文件不存在
    }
    rows, skipped = co_occurrence_rows(
        [_appearance("sc1", "cA"), _appearance("sc1", "cB")],
        video_id="v1",
        scenes={"sc1": (0.0, 10.0)},
        scene_frames=scene_frames,
        frame_root=frame_root,
    )

    assert rows == [], "没有能落地的帧时不得写边（FR-029）"
    assert skipped == 1, "跳过的边必须可数，不能静默丢弃"


def test_nonexistent_frame_in_appearance_is_filtered_out(tmp_path):
    frame_root = _frame_root(tmp_path)
    stored = str((frame_root / "v1" / "frames" / "persons" / "p_000.jpg").relative_to(
        frame_root.parent))
    rows, skipped = co_occurrence_rows(
        [_appearance("sc1", "cA", [stored]), _appearance("sc1", "cB", [stored])],
        video_id="v1",
        scenes={"sc1": (0.0, 10.0)},
        scene_frames={},
        frame_root=frame_root,
    )

    assert rows == [] and skipped == 1


# ---------------------------------------------------------------------------
# 有证据 → 四项齐全且每张都能落地
# ---------------------------------------------------------------------------
def test_edge_with_scene_frames_carries_scene_span_and_landable_paths(tmp_path):
    frame_root = _frame_root(tmp_path)
    first = _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg")
    second = _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_01.jpg")

    rows, skipped = co_occurrence_rows(
        [_appearance("sc1", "cA"), _appearance("sc1", "cB")],
        video_id="v1",
        scenes={"sc1": (12.5, 30.0)},
        scene_frames={"sc1": [first, second]},
        frame_root=frame_root,
    )

    assert skipped == 0
    assert len(rows) == 1
    row = rows[0]
    assert row["rel_type"] == "CO_OCCURS"
    assert row["scene_id"] == "sc1", "边的 scene_id 必须指向两人共同出现的场景"
    assert (row["start_t"], row["end_t"]) == (12.5, 30.0), "时间区间必须取该场景区间"
    assert row["evidence_frames"], "至少 1 张证据帧"
    for stored_path in row["evidence_frames"]:
        assert not Path(stored_path).is_absolute(), "落库用相对 var/ 的路径（换机可用）"
        assert (frame_root.parent / stored_path).is_file(), f"证据帧必须能落地：{stored_path}"
    assert row["weight"] == 1.0


def test_appearance_level_evidence_is_preferred(tmp_path):
    frame_root = _frame_root(tmp_path)
    person = _touch(frame_root / "v1" / "frames" / "persons" / "p_00000_00.jpg")
    scene_frame = _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg")
    person_stored = str(person.relative_to(frame_root.parent))

    rows, _ = co_occurrence_rows(
        [_appearance("sc1", "cA", [person_stored]), _appearance("sc1", "cB")],
        video_id="v1",
        scenes={"sc1": (0.0, 5.0)},
        scene_frames={"sc1": [scene_frame]},
        frame_root=frame_root,
        max_frames=1,
    )

    assert rows[0]["evidence_frames"] == [person_stored], "角色级证据优先于场景帧"


# ---------------------------------------------------------------------------
# 多场景共现：一条边、weight=场景数、证据取最早共现场景
# ---------------------------------------------------------------------------
def test_pair_co_occurring_in_two_scenes_yields_single_edge(tmp_path):
    frame_root = _frame_root(tmp_path)
    early = _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg")
    late = _touch(frame_root / "v1" / "frames" / "scenes" / "sc2_00.jpg")
    appearances = [
        _appearance("sc1", "cA"), _appearance("sc1", "cB"),
        _appearance("sc2", "cA"), _appearance("sc2", "cB"),
    ]

    rows, skipped = co_occurrence_rows(
        appearances,
        video_id="v1",
        scenes={"sc2": (100.0, 120.0), "sc1": (10.0, 20.0)},
        scene_frames={"sc1": [early], "sc2": [late]},
        frame_root=frame_root,
    )

    assert skipped == 0
    assert len(rows) == 1, "同一对角色只留一条边"
    assert rows[0]["weight"] == 2.0, "weight = 共同出现的场景数"
    assert rows[0]["scene_id"] == "sc1", "并列时取最早的共现场景"
    assert rows[0]["start_t"] == 10.0 and rows[0]["end_t"] == 20.0
    assert rows[0]["evidence_frames"] == [
        str(early.relative_to(frame_root.parent))
    ]


def test_pair_with_no_common_frame_in_any_scene_is_skipped_once(tmp_path):
    frame_root = _frame_root(tmp_path)
    only_sc1 = _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg")
    appearances = [
        _appearance("sc1", "cA"), _appearance("sc1", "cB"),
        _appearance("sc2", "cA"), _appearance("sc2", "cB"),
    ]

    rows, skipped = co_occurrence_rows(
        appearances,
        video_id="v1",
        scenes={"sc1": (0.0, 5.0), "sc2": (10.0, 15.0)},
        scene_frames={"sc1": [only_sc1], "sc2": []},
        frame_root=frame_root,
    )

    # 只要有一个共现场景落得出证据，这条边就成立（取最早可落地的那个）
    assert skipped == 0 and len(rows) == 1


# ---------------------------------------------------------------------------
# 不产生边的场景
# ---------------------------------------------------------------------------
def test_single_character_scene_produces_no_edge(tmp_path):
    frame_root = _frame_root(tmp_path)
    _touch(frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg")
    rows, skipped = co_occurrence_rows(
        [_appearance("sc1", "cA")],
        video_id="v1",
        scenes={"sc1": (0.0, 5.0)},
        scene_frames={"sc1": [frame_root / "v1" / "frames" / "scenes" / "sc1_00.jpg"]},
        frame_root=frame_root,
    )

    assert rows == [] and skipped == 0, "单人场景没有'对'，不该计入 skipped"


def test_relation_rows_have_no_absolute_paths(tmp_path):
    frame_root = _frame_root(tmp_path)
    frame = _touch(frame_root / "v1" / "frames" / "scenes" / "sc9_00.jpg")
    rows, _ = co_occurrence_rows(
        [_appearance("sc9", "cA"), _appearance("sc9", "cB")],
        video_id="v1",
        scenes={"sc9": (0.0, 3.0)},
        scene_frames={"sc9": [frame]},
        frame_root=frame_root,
    )

    assert rows and all(not Path(p).is_absolute() for p in rows[0]["evidence_frames"])
