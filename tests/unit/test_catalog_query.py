"""T032：目录查询工具（summary / timeline_query / skim / graph_query）——零 token 只读。"""

from __future__ import annotations

import pytest

from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.query import Catalogue
from panoptes.catalog.store import CatalogStore

TIMEBASE = {
    "timebase_version": "tb_v1",
    "fps_num": 25,
    "fps_den": 1,
    "fps": 25.0,
    "n_frames": 250,
    "duration_s": 10.0,
    "duration_us": 10_000_000,
    "container_duration_s": 10.0,
    "drift_ms": 0.0,
    "vfr": False,
    "content_hash": "sha_abc",
}

SHOTS = {
    "method": "ffmpeg-scene",
    "split_k": 3,
    "duration_s": 10.0,
    "count": 4,
    "covered_s": 10.0,
    "shots": [
        {"index": 0, "t_start": 0.0, "t_end": 2.5, "boundary_score": 0.4},
        {"index": 1, "t_start": 2.5, "t_end": 5.0, "boundary_score": 0.2},
        {"index": 2, "t_start": 5.0, "t_end": 8.0, "boundary_score": 0.1},
        {"index": 3, "t_start": 8.0, "t_end": 10.0, "boundary_score": 0.3},
    ],
}


@pytest.fixture()
def root(tmp_path):
    path = tmp_path / "catalog" / "v1"
    path.mkdir(parents=True)
    return path


def _seed(root, *, timebase: bool = True, shots: bool = True,
          ocr_items=None, mark_ready: bool = True):
    """造产物（必要时把 stage 标 ready）；返回 (CatalogStore, ArtifactStore)。"""
    store = CatalogStore(root, video_id="v1")
    artifacts = ArtifactStore(root)
    built: list[str] = []
    if timebase:
        artifacts.write("timebase", dict(TIMEBASE))
        built.append("timebase")
    if shots:
        artifacts.write("shots", dict(SHOTS))
        built.append("shots")
    if ocr_items is not None:
        artifacts.write("ocr", {"items": list(ocr_items)})
        built.append("ocr")
    if mark_ready:
        for stage in built:
            store.mark(stage, status="ready", key=f"k-{stage}", version="1")
    return store, artifacts


# -- summary -----------------------------------------------------------

def test_summary_reads_timebase_and_shots(root) -> None:
    _seed(root)
    out = Catalogue(root, video_id="v1").summary()
    assert out["available"] is True
    assert out["catalog_version"] == 2
    assert out["duration_s"] == 10.0
    assert out["fps"] == 25.0
    assert out["n_frames"] == 250
    assert out["shot_count"] == 4
    assert out["coverage_level"] == "indexed"
    assert out["missing_artifacts"] == []
    assert out["reason_zh"] and out["reason_en"]


def test_summary_missing_everything_is_catalog_missing(root) -> None:
    out = Catalogue(root).summary()
    assert out["available"] is False
    assert out["reason_code"] == "catalog_missing"
    assert out["missing_artifacts"] == ["timebase", "shots"]
    assert out["catalog_version"] == 0
    assert out["coverage_level"] == "none"
    assert "没建" in out["reason_zh"] and "not built" in out["reason_en"]
    assert "不等于" in out["reason_zh"]


def test_summary_partial_artifacts_lists_missing(root) -> None:
    _seed(root, shots=False)
    out = Catalogue(root).summary()
    assert out["available"] is False
    assert out["reason_code"] == "catalog_missing"
    assert out["missing_artifacts"] == ["shots"]
    assert "shots" in out["reason_zh"] and "shots" in out["reason_en"]


def test_summary_falls_back_to_rational_fps(root) -> None:
    _seed(root, shots=False)
    payload = dict(TIMEBASE)
    payload.pop("fps")
    ArtifactStore(root).write("timebase", payload)
    out = Catalogue(root).summary()
    assert out["missing_artifacts"] == ["shots"]  # 仍缺分镜
    # 有分镜时 fps 回退到 fps_num/fps_den
    ArtifactStore(root).write("shots", dict(SHOTS))
    out = Catalogue(root).summary()
    assert out["available"] is True and out["fps"] == 25.0


def test_summary_corrupt_artifact_is_explicit(root) -> None:
    _seed(root)
    (root / "artifacts" / "timebase.json").write_text("{oops", encoding="utf-8")
    out = Catalogue(root).summary()
    assert out["available"] is False
    assert out["reason_code"] == "artifact_corrupt"
    assert out["artifact"] == "timebase"
    assert out["catalog_version"] == 2  # 状态仍可读，不当成"没建"
    assert "timebase" in out["reason_zh"] and "timebase" in out["reason_en"]


def test_summary_corrupt_catalog_state_is_not_version_zero(root) -> None:
    _seed(root)
    (root / "catalog.json").write_text("{oops", encoding="utf-8")
    out = Catalogue(root).summary()
    assert out["available"] is False
    assert out["reason_code"] == "catalog_corrupt"
    assert out["catalog_version"] is None
    assert "reset(force=True)" in out["reason_zh"] and "reset(force=True)" in out["reason_en"]


def test_summary_malformed_payload_is_catalog_invalid(root) -> None:
    _seed(root)
    ArtifactStore(root).write("timebase", {"fps": 0, "n_frames": 0, "duration_s": 10.0})
    out = Catalogue(root).summary()
    assert out["available"] is False
    assert out["reason_code"] == "catalog_invalid"
    assert "timebase" in out["reason_zh"] and "shots" in out["reason_en"]


# -- timeline_query ----------------------------------------------------

def test_timeline_query_returns_intersecting_shots(root) -> None:
    _seed(root)
    out = Catalogue(root).timeline_query(3.0, 6.0)
    assert out["available"] is True
    assert out["coverage_level"] == "indexed"
    assert out["count"] == 2
    assert [item["index"] for item in out["items"]] == [1, 2]
    assert out["items"][0]["t_start"] == 2.5 and out["items"][0]["t_end"] == 5.0
    assert set(out["items"][0]) == {"index", "t_start", "t_end"}
    assert out["span"] == {"t_start": 3.0, "t_end": 6.0}
    assert out["reason_zh"] and out["reason_en"]


def test_timeline_query_limit_and_truncation(root) -> None:
    _seed(root)
    out = Catalogue(root).timeline_query(0.0, 10.0, limit=2)
    assert out["count"] == 4 and len(out["items"]) == 2
    assert out["truncated"] is True
    full = Catalogue(root).timeline_query(0.0, 10.0)
    assert full["count"] == 4 and len(full["items"]) == 4 and full["truncated"] is False


def test_timeline_query_swaps_reversed_span(root) -> None:
    _seed(root)
    forward = Catalogue(root).timeline_query(3.0, 6.0)
    reversed_span = Catalogue(root).timeline_query(6.0, 3.0)
    assert forward["items"] == reversed_span["items"]
    zero = Catalogue(root).timeline_query(2.5, 2.5)  # 零长度区间不命中
    assert zero["count"] == 0


def test_timeline_query_without_shots_is_shots_missing(root) -> None:
    _seed(root, shots=False)
    out = Catalogue(root).timeline_query(0.0, 5.0)
    assert out["available"] is False
    assert out["reason_code"] == "shots_missing"
    assert out["items"] == [] and out["count"] == 0
    assert out["span"] == {"t_start": 0.0, "t_end": 5.0}
    assert "分镜" in out["reason_zh"] and "shots" in out["reason_en"]


def test_timeline_query_rejects_non_numeric_span(root) -> None:
    with pytest.raises(ValueError):
        Catalogue(root).timeline_query("a", 1.0)
    with pytest.raises(ValueError):
        Catalogue(root).timeline_query(0.0, None)


# -- skim --------------------------------------------------------------

def test_skim_without_ocr_is_no_text_index(root) -> None:
    _seed(root)
    out = Catalogue(root).skim("车牌")
    assert out["available"] is False
    assert out["reason_code"] == "no_text_index"
    assert out["items"] == [] and out["count"] == 0
    assert out["coverage_level"] == "none"
    assert out["cue"] == "车牌" and out["span"] is None
    assert "不等于" in out["reason_zh"] and "not evidence" in out["reason_en"]


def test_skim_matches_case_insensitive_substring(root) -> None:
    _seed(root, ocr_items=[
        {"t_start": 0.0, "t_end": 2.0, "text": "苏F·R23P2 360记录仪"},
        {"t_start": 5.0, "t_end": 7.0, "text": "ABC-Video 时间 12:01:23"},
        {"t_start": 9.0, "t_end": 10.0, "text": "亚朵酒店"},
    ])
    out = Catalogue(root).skim("abc")
    assert out["available"] is True
    assert out["coverage_level"] == "indexed"
    assert out["count"] == 1
    item = out["items"][0]
    assert item["text"] == "ABC-Video 时间 12:01:23"
    assert item["t_start"] == 5.0 and item["t_end"] == 7.0
    assert 0.0 < item["score"] <= 1.0
    assert "命中" in item["reason_zh"] and "OCR" in item["reason_en"]
    plate = Catalogue(root).skim("r23p2")
    assert plate["count"] == 1 and plate["items"][0]["text"].startswith("苏F")


def test_skim_span_filter_and_limit(root) -> None:
    _seed(root, ocr_items=[
        {"t_start": 0.0, "t_end": 2.0, "text": "停车"},
        {"t_start": 5.0, "t_end": 7.0, "text": "倒车"},
        {"t_start": 9.0, "t_end": 10.0, "text": "堵车"},
    ])
    catalogue = Catalogue(root)
    in_window = catalogue.skim("车", span={"t_start": 4.0, "t_end": 8.0})
    assert in_window["count"] == 1 and in_window["items"][0]["text"] == "倒车"
    assert in_window["span"] == {"t_start": 4.0, "t_end": 8.0}
    limited = catalogue.skim("车", span=(0.0, 10.0), limit=1)
    assert limited["count"] == 3 and len(limited["items"]) == 1
    assert limited["truncated"] is True
    tuple_span = catalogue.skim("车", span=[9.5, 20.0])
    assert tuple_span["count"] == 1 and tuple_span["items"][0]["text"] == "堵车"


def test_skim_no_match_is_not_absence(root) -> None:
    _seed(root, ocr_items=[{"t_start": 0.0, "t_end": 2.0, "text": "站台"}])
    out = Catalogue(root).skim("坦克")
    assert out["available"] is True and out["count"] == 0 and out["items"] == []
    assert "不等于" in out["reason_zh"] and "not evidence" in out["reason_en"]


def test_skim_rejects_empty_cue_and_bad_span(root) -> None:
    _seed(root)
    with pytest.raises(ValueError):
        Catalogue(root).skim("  ")
    with pytest.raises(ValueError):
        Catalogue(root).skim("车", span="0-5")


# -- graph_query -------------------------------------------------------

def test_graph_query_without_artifacts_is_no_graph_artifact(root) -> None:
    _seed(root)
    out = Catalogue(root).graph_query()
    assert out["available"] is False
    assert out["reason_code"] == "no_graph_artifact"
    assert out["items"] == [] and out["count"] == 0
    assert out["coverage_level"] == "none"
    assert "T044" in out["reason_zh"] and "T044" in out["reason_en"]


def test_graph_query_reads_scenes_and_relations_when_present(root) -> None:
    _seed(root)
    artifacts = ArtifactStore(root)
    artifacts.write("scenes", {"scenes": [
        {"scene_id": "s1", "t_start": 0.0, "t_end": 5.0, "place_zh": "站台",
         "characters": ["甲"]},
        {"scene_id": "s2", "t_start": 5.0, "t_end": 9.0, "place_zh": "车厢"},
    ]})
    artifacts.write("relations", {"relations": [
        {"source": "甲", "target": "乙", "rel_type": "CO_OCCURS", "intervals": [[6.0, 7.0]]},
    ]})
    catalogue = Catalogue(root)
    scene_hit = catalogue.graph_query(cue="站台")
    assert scene_hit["available"] is True
    assert scene_hit["schema_provisional"] is True
    assert scene_hit["count"] == 1
    assert scene_hit["items"][0]["kind"] == "scenes"
    assert scene_hit["items"][0]["t_start"] == 0.0
    relation_hit = catalogue.graph_query(relation="co_occurs")
    assert relation_hit["count"] == 1 and relation_hit["items"][0]["kind"] == "relations"
    windowed = catalogue.graph_query(t_start=0.5, t_end=1.5)
    assert windowed["count"] == 1 and windowed["items"][0]["kind"] == "scenes"
    overlapping = catalogue.graph_query(t_start=6.0, t_end=6.5)
    assert overlapping["count"] == 2  # 场景 s2 + 关系区间


def test_graph_query_window_requires_both_bounds(root) -> None:
    _seed(root)
    with pytest.raises(ValueError):
        Catalogue(root).graph_query(t_start=1.0)


def test_graph_query_corrupt_artifact_is_explicit(root) -> None:
    _seed(root)
    (root / "artifacts" / "scenes.json").write_text("{oops", encoding="utf-8")
    out = Catalogue(root).graph_query()
    assert out["available"] is False
    assert out["reason_code"] == "artifact_corrupt"
    assert out["artifact"] == "scenes"
