"""040 FR-010：幕段 id 的唯一真值（`acts.act_segment_id`）。

修的是一个真实数据缺陷：同一个"幕"曾有两套 id——
`temporal_segments.segment_id = act_vqczg_0000` 与 `film_scenes.act_id = v_qczg_act01`，
于是"用 scene.act_id 反查幕"永远落空（原型只能靠 `acts[].scene_ids` 绕开）。

这组测试守四件事：
1. `act_segment_id` 格式稳定（`act_<视频令牌>_<4 位序号>`），跨片不撞；
2. `act_segment_rows` 与 `parent_map` 用的是**同一个** id；
3. `run_build` 写完幕段后真的把 `film_scenes.act_id` 回填了，且全部能在
   `temporal_segments(level='act')` 里找到（孤儿 = 0）；
4. 仓储拒绝手拼的旧 id（`v_qczg_act01`），不许静默写脏值。
"""

from __future__ import annotations

import pytest

from panoptes.film import acts, build as build_mod, scene_index
from panoptes.film.acts import ActAssignment
from panoptes.film.probe import FilmProfile, Shot
from panoptes.film.shot_split import SplitParams
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database

PARAMS = SplitParams(split_k=3.0, floor=0.06, ceiling=0.45, min_gap_s=0.4,
                     gradual_min_frames=3, gradual_floor_ratio=0.6,
                     target_s_per_shot=6.0)
SCENE_PARAMS = {"quantile": 0.75, "floor": 0.6, "ceiling": 0.95,
                "max_scene_s": 180.0, "gap_break_s": 8.0}


# ---------------------------------------------------------------------------
# 1. 唯一 id 生成函数
# ---------------------------------------------------------------------------
def test_act_segment_id_format_is_stable():
    assert acts.act_segment_id("v_qczg", 0) == "act_vqczg_0000"
    assert acts.act_segment_id("v_qczg", 8) == "act_vqczg_0008"
    assert acts.act_segment_id("v_xcw", 3) == "act_vxcw_0003"
    # 序号固定 4 位（跨片拼用不会因为位数不一致而错位）
    assert acts.act_segment_id("v_a", 12) == "act_va_0012"


def test_act_segment_id_never_collides_across_films():
    left = {acts.act_segment_id("v_xcw", i) for i in range(9)}
    right = {acts.act_segment_id("v_qczg", i) for i in range(9)}
    assert not (left & right), "两部片同序号的幕不能同 id"


def test_parse_and_validate():
    assert acts.parse_act_index("act_vqczg_0003") == 3
    assert acts.parse_act_index("v_qczg_act03") is None
    assert acts.parse_act_index("act_vqczg_03") is None       # 不是 4 位
    assert acts.parse_act_index("") is None
    assert acts.is_act_segment_id("v_qczg", "act_vqczg_0003") is True
    assert acts.is_act_segment_id("v_xcw", "act_vqczg_0003") is False  # 跨片


# ---------------------------------------------------------------------------
# 2. 两个消费方用同一个 id
# ---------------------------------------------------------------------------
def _act_list() -> list[ActAssignment]:
    return [
        ActAssignment(act_index=0, scene_ids=["sc1", "sc2"], t_start=0.0, t_end=20.0,
                      duration_s=20.0),
        ActAssignment(act_index=1, scene_ids=["sc3"], t_start=20.0, t_end=30.0,
                      duration_s=10.0),
    ]


def test_rows_and_parent_map_share_the_same_id():
    acts_list = _act_list()
    rows = acts.act_segment_rows(acts_list, video_id="v1", version="v@1")
    mapping = acts.parent_map(acts_list, video_id="v1")

    assert [row["segment_id"] for row in rows] == ["act_v1_0000", "act_v1_0001"]
    assert set(mapping.values()) == {row["segment_id"] for row in rows}
    assert mapping == {"sc1": "act_v1_0000", "sc2": "act_v1_0000", "sc3": "act_v1_0001"}


def test_version_tag_is_deterministic_and_sensitive():
    first = acts.version_tag(_act_list(), video_id="v1")
    second = acts.version_tag(_act_list(), video_id="v1")
    changed = acts.version_tag([
        ActAssignment(act_index=0, scene_ids=["sc1"], t_start=0.0, t_end=10.0, duration_s=10.0),
        ActAssignment(act_index=1, scene_ids=["sc2", "sc3"], t_start=10.0, t_end=30.0,
                      duration_s=20.0),
    ], video_id="v1")

    assert first == second and first.startswith(acts.METHOD + "@")
    assert first != changed, "幕划分变了，版本必须变"


# ---------------------------------------------------------------------------
# 3. 仓储拒绝旧拼法
# ---------------------------------------------------------------------------
def test_store_rejects_legacy_act_id(tmp_path):
    store = FilmStore(Database(tmp_path / "act.db"), tenant_id="t1", user_id="u1")
    store.replace_scenes("v1", [{"scene_id": "sc1", "t_start": 0, "t_end": 1,
                                 "card_status": "unreviewed"}])

    with pytest.raises(ValueError):
        store.set_scene_act_ids("v1", {"sc1": "v1_act01"})

    assert store.set_scene_act_ids("v1", {"sc1": "act_v1_0000"}) == 1
    assert store.get_scene("sc1")["act_id"] == "act_v1_0000"


# ---------------------------------------------------------------------------
# 4. run_build 回填（假阶段，不碰 ffmpeg）
# ---------------------------------------------------------------------------
class _Diag:
    notes: list[str] = []
    def as_dict(self) -> dict:
        return {}


def _fake_profile(path) -> FilmProfile:
    return FilmProfile(path=str(path), duration_s=30.0, container_duration_s=30.0,
                       width=320, height=240, fps=25.0, nb_frames=750,
                       content_hash="deadbeefdeadbeef")


def _fake_shots(video_path, profile, *, params=None):
    return [Shot(0, 0.0, 10.0), Shot(1, 10.0, 20.0), Shot(2, 20.0, 30.0)], _Diag()


def _fake_keyframes(video_path, shots, video_id, *, root=None, **kwargs):
    from pathlib import Path
    base = Path(root or "var/film") / str(video_id) / "frames"
    base.mkdir(parents=True, exist_ok=True)
    frames = {}
    for shot in shots:
        path = base / f"kf_{shot.index:05d}.jpg"
        path.write_bytes(b"\xff\xd8\xff\xd9")
        frames[shot.index] = path
    from panoptes.film.frames import KeyframeResult

    return KeyframeResult(frames=frames)


def _fake_merge(shots, signatures, *, video_id, **kwargs):
    return [
        scene_index.Scene(index=0, scene_id="sc1", t_start=0.0, t_end=20.0,
                          shot_indexes=[0, 1]),
        scene_index.Scene(index=1, scene_id="sc2", t_start=20.0, t_end=30.0,
                          shot_indexes=[2]),
    ]


def test_run_build_backfills_scene_act_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(build_mod, "probe_film", _fake_profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _fake_shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _fake_keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _fake_merge)
    monkeypatch.setattr(build_mod.acts_mod, "assign_acts",
                        lambda scenes, **kwargs: (_act_list(), None))

    db = Database(tmp_path / "build.db")
    result = build_mod.run_build(
        db, video_id="v1", video_path="ignored.mp4", tenant_id="t1", user_id="u1",
        params=PARAMS, scene_params=SCENE_PARAMS,
        frame_root=tmp_path / "var" / "film")

    store = FilmStore(db, tenant_id="t1", user_id="u1")
    scenes = {s["scene_id"]: s["act_id"] for s in store.list_scenes("v1")}
    assert scenes == {"sc1": "act_v1_0000", "sc2": "act_v1_0000"}, "run_build 必须回填 act_id"

    act_rows = db.query(
        "SELECT segment_id FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'",
        ("t1", "u1", "v1"))
    act_ids = {str(row["segment_id"]) for row in act_rows}
    assert act_ids == {"act_v1_0000", "act_v1_0001"}
    orphans = [scene_id for scene_id, act_id in scenes.items() if act_id not in act_ids]
    assert orphans == [], f"孤儿 act_id：{orphans}"
    assert result.coverage["acts_total"] == 2
