"""040 T023 / T014：`run_build` 的**生产路径**端到端骨架（不依赖视频文件）。

为什么要有这条（和 `test_act_ids.py` 的区别）
--------------------------------------------
`test_act_ids.py` 用 2 个场景 + mock 掉 `assign_acts` 来验证"回填"这一件事；
这条用 **30 个合成场景 + 真实 `assign_acts`**，验证的是：
1. 阶段顺序里幕阶段真的被执行（`stage_status.acts == "done"`，不是 skipped）；
2. 幕数落在 `FILM.act_range` 内、每幕 ≥ 内部 `min_len`；
3. `temporal_segments(level='act')` 行数 = 幕数，`film_scenes.act_id` 孤儿 = 0；
4. 镜头归属不变量成立（attributed + unprocessed = total，且 attributed = total）。

外部世界（ffprobe / ffmpeg 切分 / 抽帧）全部用确定性假实现替换；
**幕聚类用真实现**——否则这条测试又会变成"测 mock"。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.film import build as build_mod, scene_index
from panoptes.film.acts import ActsError
from panoptes.film.probe import FilmProfile, Shot
from panoptes.film.shot_split import SplitParams
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database
from panoptes.scenario.packs.film_index import FILM

PARAMS = SplitParams(split_k=float(FILM.shot_split_k), floor=float(FILM.shot_score_floor),
                     ceiling=float(FILM.shot_score_ceiling),
                     min_gap_s=float(FILM.shot_min_gap_s),
                     gradual_min_frames=int(FILM.shot_gradual_min_frames),
                     gradual_floor_ratio=float(FILM.shot_gradual_floor_ratio),
                     target_s_per_shot=float(FILM.shot_target_s_per_shot))
SCENE_PARAMS = {
    "quantile": float(FILM.scene_merge_quantile),
    "floor": float(FILM.scene_similarity_floor),
    "ceiling": float(FILM.scene_similarity_ceiling),
    "max_scene_s": float(FILM.scene_max_s),
    "gap_break_s": float(FILM.scene_gap_break_s),
}
SCENE_COUNT = 30
SCENE_SPAN = 10.0


class _Diag:
    notes: list[str] = []
    def as_dict(self) -> dict:
        return {}


def _profile(path) -> FilmProfile:
    return FilmProfile(path=str(path),
                       duration_s=SCENE_COUNT * SCENE_SPAN,
                       container_duration_s=SCENE_COUNT * SCENE_SPAN,
                       width=320, height=240, fps=25.0,
                       nb_frames=int(SCENE_COUNT * SCENE_SPAN * 25),
                       content_hash="feedfacefeedface")


def _shots(video_path, profile, *, params=None):
    # 30 个镜头，与 30 个场景 1:1，时段 [i*10, (i+1)*10)
    return [Shot(i, i * SCENE_SPAN, (i + 1) * SCENE_SPAN) for i in range(SCENE_COUNT)], _Diag()


def _keyframes(video_path, shots, video_id, *, root=None, **kwargs):
    base = Path(root or "var/film") / str(video_id) / "frames"
    base.mkdir(parents=True, exist_ok=True)
    frames = {}
    for shot in shots:
        path = base / f"kf_{shot.index:05d}.jpg"
        path.write_bytes(b"\xff\xd8\xff\xd9")
        frames[shot.index] = path
    from panoptes.film.frames import KeyframeResult

    return KeyframeResult(frames=frames)


def _scenes(shots, signatures, *, video_id, **kwargs):
    return [
        scene_index.Scene(index=i, scene_id=f"sc{i:03d}", t_start=i * SCENE_SPAN,
                          t_end=(i + 1) * SCENE_SPAN, shot_indexes=[i])
        for i in range(SCENE_COUNT)
    ]


@pytest.fixture()
def built(tmp_path, monkeypatch):
    monkeypatch.setattr(build_mod, "probe_film", _profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _scenes)
    db = Database(tmp_path / "e2e.db")
    result = build_mod.run_build(
        db, video_id="v1", video_path="ignored.mp4", tenant_id="t1", user_id="u1",
        params=PARAMS, scene_params=SCENE_PARAMS,
        frame_root=tmp_path / "var" / "film")
    return db, result


def test_run_build_runs_acts_stage_for_real(built):
    db, result = built
    coverage = result.coverage

    assert coverage["stage_status"]["acts"] == "done", coverage["stage_status"]
    act_rows = db.query(
        "SELECT segment_id, attributes_json FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'",
        ("t1", "u1", "v1"))
    low, high = int(FILM.act_range[0]), int(FILM.act_range[1])
    assert low <= len(act_rows) <= high, f"幕数 {len(act_rows)} 不在 {low}–{high}"
    assert coverage["acts_total"] == len(act_rows)

    # 每幕 ≥ min_len = max(2, 场景数 // 25)
    min_len = max(2, SCENE_COUNT // 25)
    import json
    sizes = [len(json.loads(row["attributes_json"] or "{}").get("scene_ids") or [])
             for row in act_rows]
    assert all(size >= min_len for size in sizes), sizes
    assert sum(sizes) == SCENE_COUNT


def test_run_build_backfills_act_ids_without_orphans(built):
    db, _result = built
    store = FilmStore(db, tenant_id="t1", user_id="u1")
    act_ids = {str(row["segment_id"]) for row in db.query(
        "SELECT segment_id FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'",
        ("t1", "u1", "v1"))}
    scenes = store.list_scenes("v1")
    scene_acts = [str(scene.get("act_id") or "") for scene in scenes]

    assert all(scene_acts), "每个场景都必须有 act_id"
    orphans = sorted({act_id for act_id in scene_acts if act_id not in act_ids})
    assert orphans == [], f"孤儿 act_id：{orphans}"
    assert len(set(scene_acts)) == len(act_ids), "distinct act_id 数应等于幕数"


def test_run_build_keeps_shot_coverage_invariant(built):
    db, result = built
    coverage = result.coverage
    assert coverage["shots_attributed"] + coverage["shots_unprocessed"] == coverage["shots_total"]
    assert coverage["shots_attributed"] == coverage["shots_total"] == SCENE_COUNT
    assert coverage["shots_unprocessed"] == 0


def test_acts_can_be_skipped_explicitly(tmp_path, monkeypatch):
    """`acts_enabled=False` 时必须如实标 skipped_by_caller，且不写 act 行。"""
    monkeypatch.setattr(build_mod, "probe_film", _profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _scenes)
    db = Database(tmp_path / "skip.db")
    result = build_mod.run_build(
        db, video_id="v1", video_path="ignored.mp4", tenant_id="t1", user_id="u1",
        params=PARAMS, scene_params=SCENE_PARAMS,
        frame_root=tmp_path / "var" / "film", acts_enabled=False)

    assert result.coverage["stage_status"]["acts"] == "skipped_by_caller"
    rows = db.query(
        "SELECT segment_id FROM temporal_segments WHERE level = 'act'"
        " AND tenant_id = ? AND user_id = ? AND video_id = ?", ("t1", "u1", "v1"))
    assert rows == []
    assert result.coverage["acts_total"] == 0


def test_too_few_scenes_marks_acts_skipped(tmp_path, monkeypatch):
    """场景 <2 时幕阶段必须 skipped（不允许抛异常把整个 BUILD 弄挂）。"""
    two_shots = [Shot(0, 0.0, 10.0)]
    monkeypatch.setattr(build_mod, "probe_film", _profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", lambda *a, **k: (two_shots, _Diag()))
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes",
                        lambda shots, sig, *, video_id, **k: [
                            scene_index.Scene(index=0, scene_id="sc000", t_start=0.0,
                                              t_end=10.0, shot_indexes=[0])])
    db = Database(tmp_path / "one.db")
    result = build_mod.run_build(
        db, video_id="v1", video_path="ignored.mp4", tenant_id="t1", user_id="u1",
        params=PARAMS, scene_params=SCENE_PARAMS,
        frame_root=tmp_path / "var" / "film")

    assert result.coverage["stage_status"]["acts"] == "skipped"
    assert any("无法分幕" in note for note in result.notes), result.notes


def test_rebuild_same_db_is_allowed_and_reuses_keyframes(tmp_path, monkeypatch):
    """同一 DB 重跑必须成功（场景段主键跨版本稳定，重建前要清层），且关键帧全部复用。"""
    monkeypatch.setattr(build_mod, "probe_film", _profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _scenes)
    db = Database(tmp_path / "rebuild.db")
    kwargs = dict(video_id="v1", video_path="ignored.mp4", tenant_id="t1",
                  user_id="u1", params=PARAMS, scene_params=SCENE_PARAMS,
                  frame_root=tmp_path / "var" / "film")

    first = build_mod.run_build(db, **kwargs)
    second = build_mod.run_build(db, **kwargs)  # 不能抛 UNIQUE constraint

    assert first.shots == second.shots == SCENE_COUNT
    assert first.scenes == second.scenes
    scene_rows = db.query(
        "SELECT count(*) AS total FROM temporal_segments WHERE level = 'scene'"
        " AND tenant_id = ? AND user_id = ? AND video_id = ?", ("t1", "u1", "v1"))
    assert int(scene_rows[0]["total"]) == SCENE_COUNT, "重建后不能残留/重复场景段"
    act_rows = db.query(
        "SELECT count(*) AS total FROM temporal_segments WHERE level = 'act'"
        " AND tenant_id = ? AND user_id = ? AND video_id = ?", ("t1", "u1", "v1"))
    assert int(act_rows[0]["total"]) == 9, "重建后幕段也不应重复"
