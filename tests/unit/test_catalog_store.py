"""033 T024：BUILD 目录持久化（原子写 / 坏文件不覆盖 / 状态与质量 / 阶段级覆盖）。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from panoptes.catalog import (
    CatalogCorruptError,
    CatalogDoc,
    CatalogError,
    CatalogStore,
    StageStatus,
    gate,
)
from panoptes.catalog import store as catalog_store
from panoptes.catalog.quality import check_shot_coverage, check_timebase_drift


def _store(tmp_path, name: str = "v1") -> CatalogStore:
    return CatalogStore(tmp_path / name)


def _on_disk(store: CatalogStore) -> dict:
    return json.loads(store.path.read_text(encoding="utf-8"))


def _extra_files(store: CatalogStore) -> list[str]:
    """目录里除 catalog.json 之外的文件（正常应为空，尤其是临时文件）。"""
    return sorted(path.name for path in store.root.iterdir() if path.name != "catalog.json")


# -- 读 ----------------------------------------------------------------

def test_missing_catalog_loads_empty_without_creating_file(tmp_path) -> None:
    store = _store(tmp_path)
    doc = store.load()
    assert doc.video_id == "v1"
    assert doc.catalog_version == 0
    assert doc.stages == {} and doc.quality == {}
    assert store.exists is False and store.path.exists() is False
    assert store.statuses() == {} and store.records() == {}
    assert store.stage("timebase") is None


# -- 写与版本 ----------------------------------------------------------

def test_mark_roundtrip_and_catalog_version_only_grows(tmp_path) -> None:
    store = _store(tmp_path)
    store.mark("timebase", status="ready", key="k1", version="1.0", attempts=1)
    assert store.catalog_version == 1
    assert store.stage("timebase").status is StageStatus.READY
    store.mark("timebase", status="ready", key="k2", version="1.1", attempts=2)
    assert store.catalog_version == 2
    assert store.stage("timebase").key == "k2"
    data = _on_disk(store)
    assert data["schema"] == "panoptes.catalog/v1"
    assert data["catalog_version"] == 2
    assert data["stages"]["timebase"]["status"] == "ready"
    assert data["stages"]["timebase"]["attempts"] == 2
    assert store.should_run("timebase", "k2") is False
    assert store.should_run("timebase", "k3") is True


def test_mark_hard_constraints(tmp_path) -> None:
    store = _store(tmp_path)
    with pytest.raises(ValueError, match="幂等键"):
        store.mark("timebase", status="ready")
    with pytest.raises(ValueError, match="error"):
        store.mark("timebase", status="failed")
    with pytest.raises(ValueError, match="未知 stage 状态"):
        store.mark("timebase", status="done", key="k")
    with pytest.raises(ValueError, match="stage 名称"):
        store.mark("  ", status="ready", key="k")
    with pytest.raises(ValueError, match="attempts"):
        store.mark("timebase", status="building", attempts=-1)
    assert store.statuses() == {}  # 全部被拒，目录没有被写脏


def test_save_bumps_version_and_rejects_wrong_video(tmp_path) -> None:
    store = _store(tmp_path)
    saved = store.save(CatalogDoc(video_id="v1", catalog_version=5))
    assert saved.catalog_version == 6
    with pytest.raises(ValueError, match="归属不一致"):
        store.save(CatalogDoc(video_id="other"))
    # 旧版本号不得回退
    assert store.save(CatalogDoc(video_id="v1", catalog_version=0)).catalog_version == 7


def test_atomic_write_leaves_valid_json_and_no_temp_files(tmp_path) -> None:
    store = _store(tmp_path)
    for index in range(5):
        store.mark(f"stage{index}", status="ready", key=f"k{index}")
    assert _extra_files(store) == []
    data = _on_disk(store)
    assert set(data["stages"]) == {f"stage{index}" for index in range(5)}
    assert data["catalog_version"] == 5


def test_write_failure_keeps_original_and_cleans_temp(tmp_path, monkeypatch) -> None:
    store = _store(tmp_path)
    store.mark("timebase", status="ready", key="k1")
    before = store.path.read_bytes()

    def disk_full(src, dst) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(catalog_store, "_replace", disk_full)
    with pytest.raises(OSError, match="disk full"):
        store.mark("timebase", status="ready", key="k2")
    assert store.path.read_bytes() == before  # 原子写失败不破坏旧文件
    assert _extra_files(store) == []  # 临时文件被清掉


# -- 坏文件 ------------------------------------------------------------

def test_corrupt_json_raises_and_is_never_overwritten(tmp_path) -> None:
    store = _store(tmp_path)
    store.root.mkdir(parents=True)
    bad = b'{"schema": "panoptes.catalog/v1", "stages": {'
    store.path.write_bytes(bad)
    with pytest.raises(CatalogCorruptError):
        store.load()
    with pytest.raises(CatalogCorruptError):
        store.mark("timebase", status="failed", error="x")
    with pytest.raises(CatalogCorruptError):
        store.save(CatalogDoc(video_id="v1"))
    assert store.path.read_bytes() == bad


def test_unknown_schema_and_bad_stage_record_are_corrupt(tmp_path) -> None:
    store = _store(tmp_path)
    store.root.mkdir(parents=True)
    store.path.write_text(json.dumps({"schema": "panoptes.catalog/v99", "stages": {}}),
                          encoding="utf-8")
    with pytest.raises(CatalogCorruptError, match="schema"):
        store.load()
    store.path.write_text(json.dumps({
        "schema": "panoptes.catalog/v1",
        "stages": {"timebase": {"stage": "timebase", "status": "done"}},
    }), encoding="utf-8")
    with pytest.raises(CatalogCorruptError, match="无效"):
        store.load()


def test_reset_requires_force_and_recovers_corrupt_file(tmp_path) -> None:
    store = _store(tmp_path)
    store.root.mkdir(parents=True)
    store.path.write_text("{oops", encoding="utf-8")
    with pytest.raises(CatalogError, match="force=True"):
        store.reset()
    doc = store.reset(force=True)  # 唯一绕过坏文件检查的显式人工动作
    assert doc.catalog_version == 0 and doc.stages == {}
    assert store.statuses() == {}
    assert _on_disk(store)["schema"] == "panoptes.catalog/v1"
    assert store.catalog_version == 0


# -- stale / 质量 / 覆盖 ------------------------------------------------

def test_invalidate_marks_stale_and_drops_old_quality(tmp_path) -> None:
    store = _store(tmp_path)
    report = gate([check_timebase_drift(0.0, 1 / 30)]).to_dict()
    store.mark("timebase", status="ready", key="k1", quality=report)
    assert store.quality_report("timebase")["ok"] is True
    stale = store.invalidate("timebase", "参数变更")
    assert stale is not None and stale.status is StageStatus.STALE
    assert stale.stale_reason == "参数变更"
    assert store.quality_report("timebase")["ok"] is False  # 旧报告不得继续当通过
    assert store.should_run("timebase", "k1") is True  # 同键也要重跑
    assert store.invalidate("missing-stage") is None


def test_quality_report_aggregates_and_flags_missing(tmp_path) -> None:
    store = _store(tmp_path)
    good = gate([check_timebase_drift(0.0, 1 / 30)]).to_dict()
    store.mark("timebase", status="ready", key="k1", quality=good)
    report = store.quality_report()
    assert report["ok"] is True
    assert report["stages"]["timebase"]["ok"] is True
    assert report["missing_reports"] == []
    # ready 但没有质量报告 → 汇总不得宣称通过
    store.mark("shots", status="ready", key="k2")
    report = store.quality_report()
    assert report["ok"] is False
    assert report["missing_reports"] == ["shots"]
    assert "shots" in report["summary_zh"] and "shots" in report["summary_en"]
    # 失败且没有质量报告的 stage 同样算"缺报告"：没验证过就不是通过
    store.mark("detect", status="failed", error="detector unavailable")
    assert store.quality_report()["missing_reports"] == ["detect", "shots"]
    empty = _store(tmp_path, "v9").quality_report()
    assert empty["ok"] is False and empty["summary_zh"] and empty["summary_en"]


def test_coverage_is_stage_level_and_bilingual(tmp_path) -> None:
    store = _store(tmp_path)
    empty = store.coverage()
    assert empty["complete"] is False and empty["ratio"] == 0.0
    assert empty["summary_zh"] and empty["summary_en"]
    store.mark("timebase", status="ready", key="k1")
    store.mark("shots", status="failed", error="probe failed")
    coverage = store.coverage()
    assert coverage["complete"] is False
    assert coverage["ready"] == ["timebase"] and coverage["failed"] == ["shots"]
    assert coverage["ratio"] == 0.5
    assert coverage["stages"] == {"shots": "failed", "timebase": "ready"}
    assert coverage["catalog_version"] == 2
    assert "未建齐" in coverage["summary_zh"] and "incomplete" in coverage["summary_en"]
    subset = store.coverage(required=["timebase"])
    assert subset["complete"] is True and subset["ratio"] == 1.0
    gap = store.coverage(required=["timebase", "ocr"])
    assert gap["missing"] == ["ocr"] and gap["complete"] is False
    assert "ocr" in gap["summary_zh"] and "ocr" in gap["summary_en"]


# -- 断点续跑（store 层） ----------------------------------------------

def test_run_stage_persists_building_then_ready_and_skips(tmp_path) -> None:
    store = _store(tmp_path)
    key = "k1"
    seen: dict[str, StageStatus] = {}

    def work() -> dict:
        seen["status"] = store.load().stages["timebase"].status  # 锁可重入
        return {"frames": 5}

    run = store.run_stage("timebase", key, work, version="1.0")
    assert run.ok is True and run.value == {"frames": 5}
    assert seen["status"] is StageStatus.BUILDING  # 先落 building，崩溃不会留旧 ready
    assert store.stage("timebase").status is StageStatus.READY
    assert store.stage("timebase").version == "1.0"
    assert store.catalog_version == 2  # building + ready 两次写
    calls: list[int] = []
    again = store.run_stage("timebase", key, lambda: calls.append(1))
    assert again.skipped is True and calls == []
    assert store.catalog_version == 2  # 幂等跳过不写盘


def test_run_stage_failure_persists_error_and_can_retry(tmp_path) -> None:
    store = _store(tmp_path)

    def boom() -> None:
        raise TimeoutError("解码超时")

    run = store.run_stage("detect", "k1", boom)
    assert run.ok is False and run.value is None
    stored = store.stage("detect")
    assert stored.status is StageStatus.FAILED
    assert "解码超时" in stored.error
    assert store.should_run("detect", "k1") is True
    retry = store.run_stage("detect", "k1", lambda: "ok")
    assert retry.ok is True
    assert store.stage("detect").attempts == 2
    assert store.stage("detect").error == ""


def test_run_stage_quality_gate_failure_persists_report(tmp_path) -> None:
    store = _store(tmp_path)
    run = store.run_stage(
        "shots", "k1", lambda: [],
        gate=lambda value: [check_shot_coverage(90.0, 100.0)],
    )
    assert run.ok is False
    stored = store.stage("shots")
    assert stored.status is StageStatus.FAILED
    assert "quality_gate_failed" in stored.error
    assert store.quality_report("shots")["ok"] is False


def test_run_stage_keyboard_interrupt_leaves_building_on_disk(tmp_path) -> None:
    store = _store(tmp_path)

    def interrupted() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        store.run_stage("ocr", "k1", interrupted)
    assert store.stage("ocr").status is StageStatus.BUILDING
    assert store.should_run("ocr", "k1") is True  # 下次启动必然重跑，不把半成品当完成


# -- 并发 --------------------------------------------------------------

def test_concurrent_marks_are_serialized(tmp_path) -> None:
    store = _store(tmp_path, "concurrent")

    def worker(index: int) -> None:
        for _ in range(10):
            store.mark(f"stage{index}", status="building")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(8)))
    doc = store.load()
    assert len(doc.stages) == 8
    assert doc.catalog_version == 80  # 每次 mark 一次写，没被撕开
    assert _extra_files(store) == []
    assert _on_disk(store)["catalog_version"] == 80
