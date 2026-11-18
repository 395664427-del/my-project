"""040 任务 B：appearance 的 person 检测框（bbox）落库 + 服务端聚合。

为什么是 `film_appearances.evidence_frames` 而不是新增迁移：
V24 已有这一列，语义就是"该出场的证据帧"；bbox 属于同一份证据。`candidate_ids`
是跨簇候选用的，语义不同。复用旧列不改 schema，旧数据（空数组）天然兼容。

纪律：只存检测器给出的 `person` 框（**原图像素坐标**，未外扩），并同时记录
`frame_w/frame_h`——没有帧尺寸，前端无法按比例换算，等于坏数据。不画人脸、不画身份。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from panoptes.film.characters import Cluster, PersonCrop, character_rows

REPO = Path(__file__).resolve().parents[3]


def _crop(*, index: int, bbox=(10.0, 20.0, 30.0, 40.0), frame_w=320, frame_h=240,
          frame="film/v1/frames/kf_00000.jpg", with_bbox=True) -> PersonCrop:
    crop = PersonCrop(
        scene_id="sc1",
        shot_index=index,
        t_s=float(index),
        bbox=(5.0, 10.0, 60.0, 80.0),          # 外扩后的裁片框
        crop_path=Path(f"/tmp/p_{index:05d}.jpg"),
        confidence=0.87,
        descriptor={"hue": 1, "low": 1, "bright": 1},
        vector=[0.1, 0.2, 0.3, 0.4],
    )
    if with_bbox:
        crop.det_bbox = bbox
    crop.frame_path = Path(frame) if frame else None
    crop.frame_w = frame_w
    crop.frame_h = frame_h
    return crop


def _rows(*crops: PersonCrop, var_dir=None):
    cluster = Cluster(cluster_id="ch00")
    for crop in crops:
        cluster.add(crop)
    return character_rows([cluster], video_id="v1", var_dir=var_dir)


def test_bbox_is_persisted_in_original_frame_coordinates(tmp_path):
    _characters, appearances = _rows(_crop(index=0), var_dir=tmp_path)

    assert len(appearances) == 1
    evidence = appearances[0]["evidence_frames"]
    assert len(evidence) == 1
    entry = evidence[0]
    assert entry["frame"] == "film/v1/frames/kf_00000.jpg", "应转成相对 var/ 的路径"
    assert (entry["x"], entry["y"], entry["w"], entry["h"]) == (10.0, 20.0, 30.0, 40.0), \
        "必须是检测器原图框，不是外扩后的裁片框"
    assert entry["frame_w"] == 320 and entry["frame_h"] == 240
    assert entry["label"] == "person"
    assert entry["confidence"] == pytest.approx(0.87)


def test_bbox_stays_inside_frame(tmp_path):
    _characters, appearances = _rows(
        _crop(index=0, bbox=(290.0, 200.0, 30.0, 40.0)), var_dir=tmp_path)
    entry = appearances[0]["evidence_frames"][0]

    assert entry["x"] >= 0 and entry["y"] >= 0
    assert entry["x"] + entry["w"] <= entry["frame_w"]
    assert entry["y"] + entry["h"] <= entry["frame_h"]


def test_missing_detector_box_yields_empty_evidence(tmp_path):
    _characters, appearances = _rows(_crop(index=0, with_bbox=False), var_dir=tmp_path)
    assert appearances[0]["evidence_frames"] == [], \
        "没有检测框时必须是空数组，不能塞裁片框冒充"


def test_missing_frame_size_yields_empty_evidence(tmp_path):
    crop = _crop(index=0)
    crop.frame_w = None
    crop.frame_h = None
    _characters, appearances = _rows(crop, var_dir=tmp_path)
    assert appearances[0]["evidence_frames"] == [], "缺 frame_w/h 时宁可不画"


def _studio():
    spec = importlib.util.spec_from_file_location(
        "film_studio_server", REPO / "scripts" / "film_studio_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_annotations_group_boxes_by_frame(tmp_path):
    studio = _studio()
    apps = [
        {"scene_id": "sc1", "evidence_frames": [
            {"frame": "film/v1/frames/kf_00000.jpg", "x": 10, "y": 20, "w": 30, "h": 40,
             "frame_w": 320, "frame_h": 240, "confidence": 0.9}]},
        {"scene_id": "sc1", "evidence_frames": [
            {"frame": "film/v1/frames/kf_00000.jpg", "x": 100, "y": 50, "w": 20, "h": 60,
             "frame_w": 320, "frame_h": 240, "confidence": 0.8}]},
        {"scene_id": "sc2", "evidence_frames": []},
    ]
    grouped = studio._annotations_by_scene(apps)

    assert set(grouped) == {"sc1"}
    group = grouped["sc1"]["film/v1/frames/kf_00000.jpg"]
    assert group["frame_w"] == 320 and group["frame_h"] == 240
    assert len(group["boxes"]) == 2, "同一帧的两个人必须合并成一个 annotation 的两个框"
    assert group["boxes"][0]["conf"] == 0.9
    assert grouped.get("sc2", {}) == {}


def test_frame_url_is_encoded_and_route_only_serves_var():
    studio = _studio()
    url = studio._frame_url("xcw", "film/v_xcw/frames/kf_00001.jpg")
    assert url.startswith("/api/film/frame?film=xcw&path=")
    assert "film%2Fv_xcw" in url
    assert studio._frame_file("../../etc/passwd") is None
    assert studio._frame_file("film/v_xcw/frames/nope.jpg") is None
