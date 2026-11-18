"""040 T014 / FR-002：`run_build` 的**协作取消**。

要守的三件事：
1. 取消发生在阶段边界 → 抛 `BuildCancelled`，索引写
   `status=failed` + `cancelled=true / cancelled_at_stage / interrupted=true /
   reason=cancelled_by_user`；
2. **已写入的行不回滚**（取消点在镜头之后时，镜头行必须还在）；
3. 没请求取消时，`cancelled` 字段**不出现**——"没检查过取消"与"检查了没取消"
   不能都写成 `false`。

这里不碰 ffmpeg、不碰真实片：`probe_film` / 镜头检测 / 关键帧 / 场景合并全部替换成
确定性假实现，只验证编排与取消语义（这些阶段的正确性由各自的单测覆盖）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.film import build as build_mod
from panoptes.film import scene_index
from panoptes.film.build import BuildCancelled, run_build
from panoptes.film.probe import FilmProfile, Shot
from panoptes.film.shot_split import SplitParams
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database

PARAMS = SplitParams(split_k=3.0, floor=0.06, ceiling=0.45, min_gap_s=0.4,
                     gradual_min_frames=3, gradual_floor_ratio=0.6,
                     target_s_per_shot=6.0)
SCENE_PARAMS = {"quantile": 0.75, "floor": 0.6, "ceiling": 0.95,
                "max_scene_s": 180.0, "gap_break_s": 8.0}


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


@pytest.fixture()
def staged(monkeypatch, tmp_path):
    """把对外部世界的依赖全部换成确定性假实现，并返回 (db, frame_root)。"""
    monkeypatch.setattr(build_mod, "probe_film", _fake_profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _fake_shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _fake_keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _fake_merge)
    monkeypatch.setattr(build_mod.segment_repo, "delete_version", lambda *a, **k: None)
    monkeypatch.setattr(build_mod.segment_repo, "create_segments", lambda *a, **k: None)
    db = Database(tmp_path / "cancel.db")
    frame_root = tmp_path / "var" / "film"
    return db, frame_root


def _build(db, frame_root, *, cancel_check=None):
    return run_build(
        db,
        video_id="v1",
        video_path="ignored.mp4",
        tenant_id="t1",
        user_id="u1",
        params=PARAMS,
        scene_params=SCENE_PARAMS,
        frame_root=frame_root,
        adaptive=True,
        cancel_check=cancel_check,
    )


def test_cancel_before_any_stage_writes_cancel_metadata(staged, tmp_path):
    db, frame_root = staged
    store = FilmStore(db, tenant_id="t1", user_id="u1")

    with pytest.raises(BuildCancelled) as caught:
        _build(db, frame_root, cancel_check=lambda: True)

    assert caught.value.stage == "queued"
    index = store.get_index("v1") or {}
    assert index["status"] == "failed"
    coverage = index["coverage_json"]
    assert coverage["cancelled"] is True
    assert coverage["interrupted"] is True
    assert coverage["cancel_effective"] is True
    assert coverage["cancelled_at_stage"] == "queued"
    assert coverage["reason"] == "cancelled_by_user"
    assert coverage["cancelled_at"]
    # 一步都没跑，就不该有镜头/场景行
    assert store.list_shots("v1") == []
    assert store.list_scenes("v1") == []


def test_cancel_after_shots_keeps_written_rows(staged):
    """取消点在 "shots" 之后：镜头行已写，必须保留；场景行尚未写。"""
    db, frame_root = staged
    store = FilmStore(db, tenant_id="t1", user_id="u1")
    calls = {"n": 0}

    def cancel_check() -> bool:
        calls["n"] += 1
        # 1: 开跑前；2: decode 边界；3: shots 边界 → 在这里取消
        return calls["n"] >= 3

    with pytest.raises(BuildCancelled) as caught:
        _build(db, frame_root, cancel_check=cancel_check)

    assert caught.value.stage == "shots"
    shots = store.list_shots("v1")
    assert len(shots) == 3, "取消前已落库的镜头必须保留（不回滚）"
    assert all(not (s["scene_id"] or "").strip() for s in shots), "场景归属还没写"
    assert store.list_scenes("v1") == []
    coverage = (store.get_index("v1") or {})["coverage_json"]
    assert coverage["cancelled"] is True
    assert coverage["cancelled_at_stage"] == "shots"
    assert coverage["stage_status"]["decode"] == "done"


def test_without_cancel_build_completes_and_has_no_cancelled_key(staged):
    db, frame_root = staged

    result = _build(db, frame_root, cancel_check=None)

    store = FilmStore(db, tenant_id="t1", user_id="u1")
    index = store.get_index("v1") or {}
    assert result.shots == 3 and result.scenes == 2
    assert index["status"] == "ready"
    coverage = index["coverage_json"]
    assert "cancelled" not in coverage, "没取消就不写 cancelled（不能写 false 冒充已检查）"
    assert "interrupted" not in coverage
    assert coverage["shots_total"] == 3
    assert coverage["shots_attributed"] == 3
    assert coverage["relations_total"] == 0, "没有检测器/嵌入器时不产生角色与关系"


def test_cancel_check_vetoes_cleanly_only_once(staged):
    """取消检查返回 False 时继续跑；返回 True 的瞬间才停 —— 不能在 False 时误停。"""
    db, frame_root = staged
    store = FilmStore(db, tenant_id="t1", user_id="u1")
    calls = {"n": 0}

    def cancel_check() -> bool:
        calls["n"] += 1
        return calls["n"] == 2  # 只在 decode 边界取消一次

    with pytest.raises(BuildCancelled) as caught:
        _build(db, frame_root, cancel_check=cancel_check)

    assert caught.value.stage == "decode"
    assert store.list_shots("v1") == [], "decode 之后就停，镜头还没开始"
    coverage = (store.get_index("v1") or {})["coverage_json"]
    assert coverage["cancel_effective"] is True
