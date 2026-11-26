"""033 T023：BUILD 阶段键与断点续跑（框架层，不跑真实 stage、不接 ffmpeg/模型）。"""

from __future__ import annotations

import pytest

from panoptes.catalog import stages
from panoptes.catalog.stages import StageRecord, StageStatus
from panoptes.catalog.quality import (
    check_ocr_confidence,
    check_shot_coverage,
    check_timebase_drift,
    check_track_continuity,
)

#: 五个键分量齐备的基准输入。
BASE = {
    "content_hash": "ch-1",
    "stage": "shots",
    "stage_version": "1.0",
    "params_hash": "ph-1",
    "upstream_hash": "uh-1",
}


def _record(**overrides) -> StageRecord:
    data = {"stage": "shots", "key": stages.stage_key(**BASE), "version": "1.0",
            "status": StageStatus.READY, "attempts": 1,
            "started_at": "2026-11-10T00:00:00Z", "finished_at": "2026-11-10T00:00:05Z"}
    data.update(overrides)
    return StageRecord(**data)


def _clock() -> object:
    """确定化时间源：每次调用返回 t1、t2、t3……"""
    stamps: list[str] = []

    def tick() -> str:
        stamps.append(f"t{len(stamps) + 1}")
        return stamps[-1]

    return tick


# -- stage_key ---------------------------------------------------------

def test_stage_key_is_16_hex_and_deterministic() -> None:
    key = stages.stage_key(**BASE)
    assert key == stages.stage_key(**BASE)
    assert key == stages.stage_key("ch-1", "shots", "1.0", "ph-1", "uh-1")  # 位置参数
    assert len(key) == stages.STAGE_KEY_LEN == 16
    assert all(char in "0123456789abcdef" for char in key)


@pytest.mark.parametrize("field,value", [
    ("content_hash", "ch-2"),
    ("stage", "detect"),
    ("stage_version", "1.1"),
    ("params_hash", "ph-2"),
    ("upstream_hash", "uh-2"),
])
def test_stage_key_changes_with_every_component(field: str, value: str) -> None:
    changed = dict(BASE)
    changed[field] = value
    assert stages.stage_key(**changed) != stages.stage_key(**BASE)


def test_stage_key_has_no_delimiter_collision() -> None:
    assert stages.stage_key("a|b", "c") != stages.stage_key("a", "b|c")


def test_stage_key_rejects_empty_and_bad_types() -> None:
    with pytest.raises(ValueError):
        stages.stage_key("", "shots")
    with pytest.raises(ValueError):
        stages.stage_key("ch-1", "   ")
    with pytest.raises(TypeError):
        stages.stage_key({"hash": "ch-1"}, "shots")  # dict 的插入顺序会污染键
    with pytest.raises(TypeError):
        stages.stage_key("ch-1", "shots", params_hash={"a": 1})
    with pytest.raises(TypeError):
        stages.stage_key("ch-1", "shots", stage_version=True)


# -- should_run --------------------------------------------------------

def test_should_run_matrix() -> None:
    key = stages.stage_key(**BASE)
    assert stages.should_run(None, key) is True
    # ready + 同键 → 跳过（幂等）
    assert stages.should_run(_record(status="ready", key=key), key) is False
    # ready 但键不同（参数/上游变了）→ 重跑
    assert stages.should_run(_record(status="ready", key=key),
                             stages.stage_key(**{**BASE, "params_hash": "ph-2"})) is True
    # ready 却没有键 → 无法判定，按"要跑"处理
    assert stages.should_run(_record(status="ready", key=""), key) is True
    # failed 可重试、stale 重跑、building 视为上次没跑完
    for status in ("failed", "stale", "building"):
        assert stages.should_run(_record(status=status, key=key), key) is True


def test_should_run_rejects_empty_key() -> None:
    with pytest.raises(ValueError):
        stages.should_run(_record(), "")


# -- run_stage ---------------------------------------------------------

def test_run_stage_success_marks_ready_then_skips() -> None:
    key = stages.stage_key(**BASE)
    tick = _clock()
    calls: list[int] = []
    run = stages.run_stage(None, key, lambda: calls.append(1) or {"shots": 3},
                           stage="shots", version="1.0", clock=tick)
    assert run.skipped is False and run.ok is True
    record = run.record
    assert record.status is StageStatus.READY
    assert record.key == key and record.version == "1.0" and record.attempts == 1
    assert record.started_at == "t1" and record.finished_at == "t2"  # type: ignore[attr-defined]
    assert record.error == "" and record.quality is None
    assert run.value == {"shots": 3}
    # 第二次同键：不再执行，也不给内存值（产物要从磁盘读）
    again = stages.run_stage(record, key, lambda: pytest.fail("同键不应重跑"), clock=tick)
    assert again.skipped is True and again.ok is True and again.value is None
    assert again.record == record
    assert len(calls) == 1


def test_run_stage_failure_keeps_error_and_retry_runs_again() -> None:
    key = stages.stage_key(**BASE)

    def boom() -> None:
        raise RuntimeError("检测器没权重")

    failed = stages.run_stage(None, key, boom, stage="detect", version="1.0")
    record = failed.record
    assert record.status is StageStatus.FAILED
    assert record.error.startswith("RuntimeError:") and "检测器没权重" in record.error
    assert record.key == key and record.finished_at and record.attempts == 1
    assert failed.ok is False and failed.value is None

    retry = stages.run_stage(record, key, lambda: 42, stage="detect")
    assert retry.ok is True and retry.value == 42
    assert retry.record.attempts == 2 and retry.record.error == ""


def test_run_stage_gate_failure_marks_failed_with_report() -> None:
    key = stages.stage_key(**BASE)
    run = stages.run_stage(
        None, key, lambda: {"shots": 1}, stage="shots",
        gate=lambda value: [check_shot_coverage(90, 100)],
    )
    assert run.ok is False and run.value is None
    assert run.record.status is StageStatus.FAILED
    assert run.record.error.startswith("quality_gate_failed:")
    assert "shot_coverage" in run.record.error
    assert run.record.quality is not None and run.record.quality["ok"] is False


def test_run_stage_gate_pass_records_four_checks() -> None:
    key = stages.stage_key(**BASE)
    run = stages.run_stage(
        None, key, lambda: "built", stage="timebase",
        gate=lambda value: [
            check_timebase_drift(0.001, 1 / 30),
            check_shot_coverage(10.0, 10.0),
            check_track_continuity(0.9, 0.8),
            check_ocr_confidence([0.9, 0.8, 0.7], 0.6),
        ],
    )
    assert run.ok is True and run.value == "built"
    quality = run.record.quality
    assert quality is not None and quality["ok"] is True
    assert len(quality["checks"]) == 4
    assert quality["summary_zh"] and quality["summary_en"]


def test_run_stage_requires_stage_name_and_key() -> None:
    key = stages.stage_key(**BASE)
    with pytest.raises(ValueError):
        stages.run_stage(None, "", lambda: 1, stage="shots")
    with pytest.raises(ValueError):
        stages.run_stage(None, key, lambda: 1)  # 没有 stage 名也无记录


def test_on_start_sees_building_record_and_can_block_run() -> None:
    key = stages.stage_key(**BASE)
    seen: list[StageRecord] = []
    run = stages.run_stage(None, key, lambda: 1, stage="shots", on_start=seen.append)
    assert len(seen) == 1
    assert seen[0].status is StageStatus.BUILDING
    assert seen[0].key == key and seen[0].attempts == 1
    assert run.record.status is StageStatus.READY

    def disk_full(record: StageRecord) -> None:
        raise OSError("磁盘满了")

    with pytest.raises(OSError, match="磁盘满了"):
        stages.run_stage(None, key, lambda: pytest.fail("落盘失败就不该执行"), stage="shots",
                         on_start=disk_full)


def test_keyboard_interrupt_is_not_swallowed() -> None:
    """进程被杀/中断要冒泡，不能记成 failed 或 ready（磁盘上留 building 给下次重跑）。"""

    def interrupted() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stages.run_stage(None, stages.stage_key(**BASE), interrupted, stage="ocr")


# -- StageRecord 序列化 ------------------------------------------------

def test_record_roundtrip_and_status_coercion() -> None:
    record = _record(status="failed", key="k", error="boom", attempts=2,
                     quality={"ok": False, "checks": [], "failed": ["shot_coverage"]},
                     meta={"note": "x"})
    data = record.to_dict()
    assert data["status"] == "failed"
    assert StageRecord.from_dict(data) == record
    # 未知字段忽略（向前兼容），已知字段非法直接报错
    assert StageRecord.from_dict({**data, "future_field": 1}) == record
    with pytest.raises(ValueError):
        StageRecord.from_dict({"stage": "shots", "status": "done"})
    with pytest.raises(ValueError):
        StageRecord.from_dict({"stage": ""})
    with pytest.raises(ValueError):
        StageRecord.from_dict({"stage": "shots", "attempts": "3"})
    with pytest.raises(ValueError):
        StageRecord.from_dict({"stage": "shots", "quality": "not-a-report"})
    with pytest.raises(ValueError):
        StageRecord(stage="shots", status="ready", attempts=-1)
    assert StageRecord(stage="shots", status="ready").status is StageStatus.READY
