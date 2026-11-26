"""T033：按目标判定目录就绪（`ready_for`）——缺什么列什么，不静默 direct。"""

from __future__ import annotations

import pytest

from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.ready import GOAL_STAGES, ready_for
from panoptes.catalog.store import CatalogStore

MINIMAL_TIMEBASE = {
    "timebase_version": "tb_v1", "fps_num": 25, "fps_den": 1, "fps": 25.0,
    "n_frames": 250, "duration_s": 10.0, "drift_ms": 0.0, "content_hash": "sha_abc",
}
MINIMAL_SHOTS = {
    "duration_s": 10.0, "count": 1, "covered_s": 10.0,
    "shots": [{"index": 0, "t_start": 0.0, "t_end": 10.0}],
}


@pytest.fixture()
def root(tmp_path):
    path = tmp_path / "catalog" / "v1"
    path.mkdir(parents=True)
    return path


def _store(root) -> CatalogStore:
    return CatalogStore(root, video_id="v1")


def _mark(store: CatalogStore, *stages: str, status: str = "ready") -> None:
    for stage in stages:
        store.mark(stage, status=status, key=f"k-{stage}-{status}")


# -- 映射 --------------------------------------------------------------

def test_goal_stages_mapping_is_explicit() -> None:
    assert GOAL_STAGES == {
        "locate": ("timebase", "shots"),
        "timeline": ("timebase", "shots"),
        "measure": ("timebase", "shots"),
        "count": ("timebase", "shots", "tracks"),
        "read_text": ("timebase", "shots", "ocr"),
        "speech": ("timebase", "asr"),
        "reference": ("timebase", "shots"),
    }


# -- 就绪 / 缺 stage ---------------------------------------------------

def test_ready_when_all_required_stages_ready(root) -> None:
    store = _store(root)
    _mark(store, "timebase", "shots")
    out = ready_for("locate", store)
    assert out["goal"] == "locate"
    assert out["ready"] is True
    assert out["required"] == ["timebase", "shots"]
    assert out["ready_stages"] == ["timebase", "shots"]
    assert out["missing"] == []
    alternative = out["alternative"]
    assert alternative["action"] == "direct_pass" and alternative["available"] is True
    assert "索引级" in alternative["detail_zh"] and "index-level" in alternative["detail_en"]


def test_missing_stage_lists_hint_and_fallback(root) -> None:
    store = _store(root)
    _mark(store, "timebase")
    out = ready_for("locate", store)
    assert out["ready"] is False
    assert out["required"] == ["timebase", "shots"]
    assert out["ready_stages"] == ["timebase"]
    assert len(out["missing"]) == 1
    item = out["missing"][0]
    assert item["stage"] == "shots" and item["status"] == "missing"
    assert "补建" in item["hint_zh"] and "build" in item["hint_en"]
    alternative = out["alternative"]
    assert alternative["available"] is True  # 兜底永远可用，但不静默
    assert "shots(missing)" in alternative["detail_zh"]
    assert "cross-time" in alternative["detail_en"]


def test_extra_stages_required_for_count_and_read_text(root) -> None:
    store = _store(root)
    _mark(store, "timebase", "shots")
    count = ready_for("count", store)
    assert count["required"] == ["timebase", "shots", "tracks"]
    assert [item["stage"] for item in count["missing"]] == ["tracks"]
    read_text = ready_for("read_text", store)
    assert read_text["required"] == ["timebase", "shots", "ocr"]
    assert [item["stage"] for item in read_text["missing"]] == ["ocr"]
    speech = ready_for("speech", store)
    assert speech["required"] == ["timebase", "asr"]
    assert [item["stage"] for item in speech["missing"]] == ["asr"]


def test_failed_stage_reports_status_and_error_hint(root) -> None:
    store = _store(root)
    _mark(store, "timebase")
    store.mark("shots", status="failed", error="ffmpeg missing")
    out = ready_for("measure", store)
    assert out["ready"] is False
    item = out["missing"][0]
    assert item["status"] == "failed"
    assert "上次失败" in item["hint_zh"] and "failed" in item["hint_en"]
    assert "ffmpeg missing" in item["hint_zh"]


def test_stale_stage_must_rerun(root) -> None:
    store = _store(root)
    _mark(store, "timebase", "shots")
    store.invalidate("shots", "params changed")
    out = ready_for("timeline", store)
    item = out["missing"][0]
    assert item["status"] == "stale"
    assert "过期" in item["hint_zh"] and "stale" in item["hint_en"]
    assert "params changed" in item["hint_zh"]


def test_building_stage_counts_as_not_ready(root) -> None:
    store = _store(root)
    _mark(store, "timebase")
    store.mark("shots", status="building")
    out = ready_for("locate", store)
    item = out["missing"][0]
    assert item["status"] == "building"
    assert "没跑完" in item["hint_zh"] and "interrupted" in item["hint_en"]


# -- 未知 goal ---------------------------------------------------------

def test_unknown_goal_raises() -> None:
    with pytest.raises(ValueError) as excinfo:
        ready_for("teleport", _store_root_placeholder())  # 未知 goal 先报错，不碰 store
    message = str(excinfo.value)
    assert "未知 goal" in message and "locate" in message and "read_text" in message
    with pytest.raises(ValueError):
        ready_for("", _store_root_placeholder())


def _store_root_placeholder():
    """未知 goal 时不应访问 store；给一个会在访问时报错的占位对象。"""

    class Boom:
        def records(self):  # pragma: no cover - 只有实现违规访问时才触发
            raise AssertionError("未知 goal 不应读 store")

    return Boom()


# -- 产物存在性校验（可选） --------------------------------------------

def test_artifact_presence_check_when_store(root) -> None:
    store = _store(root)
    _mark(store, "timebase", "shots")
    artifacts = ArtifactStore(root)
    untrustworthy = ready_for("locate", store, artifacts=artifacts)
    assert untrustworthy["ready"] is False
    assert {(item["stage"], item["status"]) for item in untrustworthy["missing"]} == {
        ("timebase", "artifact_missing"), ("shots", "artifact_missing")}
    assert "artifacts/timebase.json" in untrustworthy["missing"][0]["hint_zh"]
    assert "rebuild" in untrustworthy["missing"][0]["hint_en"]
    artifacts.write("timebase", dict(MINIMAL_TIMEBASE))
    artifacts.write("shots", dict(MINIMAL_SHOTS))
    trusted = ready_for("locate", store, artifacts=artifacts)
    assert trusted["ready"] is True and trusted["missing"] == []


# -- 状态文件损坏 ------------------------------------------------------

def test_corrupt_state_reports_unknown_not_ready(root) -> None:
    store = _store(root)
    _mark(store, "timebase", "shots")
    (root / "catalog.json").write_text("{oops", encoding="utf-8")
    out = ready_for("locate", store)
    assert out["ready"] is False
    assert out["ready_stages"] == []
    assert {item["status"] for item in out["missing"]} == {"unknown"}
    assert "目录状态读不出来" in out["missing"][0]["hint_zh"]
    assert "unreadable" in out["missing"][0]["hint_en"]
