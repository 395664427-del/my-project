"""T107 / FR-099：能力独立开关 `PANOPTES_CAP_<OP>`。

纪律：

1. 开关**只认一个来源**：`settings` 映射（测试/按 profile 注入）或进程环境变量。
2. `0` / `false` / `off`（大小写不敏感、忽略空白）= 关闭；未设置或其它值 = 开启。
   拼错的值按开启处理——不能因为一个 typo 静默把能力关掉。
3. 关闭的能力在 `runtime_snapshot` 里 `available=False` + `blocked_by` 明确写
   "已关闭（开关名）"，并把开关状态写进 `disabled` 字段（FR-099 的可回滚/可 A/B 依据）。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import catalogue
from panoptes.agent.tools import PRIMITIVES


def _clear_all(monkeypatch) -> None:
    for op in PRIMITIVES:
        monkeypatch.delenv(f"PANOPTES_CAP_{op.upper()}", raising=False)


# ---------------------------------------------------------------------------
# 开 / 关 / 非法值
# ---------------------------------------------------------------------------
def test_unset_switch_keeps_every_capability_on(monkeypatch) -> None:
    _clear_all(monkeypatch)
    assert catalogue.enabled("measure") is True
    assert catalogue.disabled_ops() == []


@pytest.mark.parametrize(
    "value", ["0", "false", "FALSE", "off", "OFF", "  off  ", " 0 "],
)
def test_disabled_values_turn_the_capability_off(monkeypatch, value: str) -> None:
    monkeypatch.setenv("PANOPTES_CAP_MEASURE", value)
    assert catalogue.enabled("measure") is False
    assert "measure" in catalogue.disabled_ops()


@pytest.mark.parametrize(
    "value",
    ["1", "true", "TRUE", "on", "yes", "enabled", "banana", "", "no"],
)
def test_enabled_and_illegal_values_do_not_disable(monkeypatch, value: str) -> None:
    """非法值不得被当作关闭：默认开启，宁可多跑不可少说。"""
    monkeypatch.setenv("PANOPTES_CAP_TRACK", value)
    assert catalogue.enabled("track") is True
    assert catalogue.disabled_ops() == []


def test_read_text_switch_name_uppercases_the_op(monkeypatch) -> None:
    _clear_all(monkeypatch)
    monkeypatch.setenv("PANOPTES_CAP_READ_TEXT", "off")
    assert catalogue.enabled("read_text") is False
    assert catalogue.disabled_ops() == ["read_text"]


def test_disabled_ops_follow_primitive_order() -> None:
    settings = {
        "PANOPTES_CAP_READ_TEXT": "0",
        "PANOPTES_CAP_TRACK": "off",
        "PANOPTES_CAP_SCAN": "false",
    }
    assert catalogue.disabled_ops(settings) == ["scan", "track", "read_text"]


# ---------------------------------------------------------------------------
# settings 映射是权威来源
# ---------------------------------------------------------------------------
def test_settings_mapping_overrides_process_env(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_CAP_MEASURE", "0")
    # 映射里缺这个键 = 未设置（不回头读环境变量），能力按开启处理。
    assert catalogue.enabled("measure", {}) is True
    assert catalogue.enabled("measure", {"PANOPTES_CAP_MEASURE": "off"}) is False
    assert catalogue.disabled_ops({}) == []
    assert catalogue.disabled_ops({"PANOPTES_CAP_MEASURE": "false"}) == ["measure"]


def test_non_mapping_settings_falls_back_to_process_env(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_CAP_CATALOG", "off")
    assert catalogue.enabled("catalog", object()) is False


# ---------------------------------------------------------------------------
# runtime_snapshot：关闭能力必须说出来，且不篡改静态状态/其它能力
# ---------------------------------------------------------------------------
def test_runtime_snapshot_marks_disabled_capability_as_blocked() -> None:
    base = catalogue.runtime_snapshot(
        has_index=True, has_vision=True, has_ocr=True, has_speech=True)
    snap = catalogue.runtime_snapshot(
        has_index=True, has_vision=True, has_ocr=True, has_speech=True,
        settings={"PANOPTES_CAP_TRACK": "off"})
    base_by = {entry["op"]: entry for entry in base["tools"]}
    by = {entry["op"]: entry for entry in snap["tools"]}

    assert by["track"]["available"] is False
    assert by["track"]["blocked_by"] == "已关闭（PANOPTES_CAP_TRACK）"
    # 开关不篡改能力目录里的静态状态（status 仍来自 tools_registry）。
    assert by["track"]["status"] == base_by["track"]["status"]
    assert snap["disabled"] == ["track"]
    assert base["disabled"] == []

    # 其它能力逐字段不变；ready 只少掉被关闭的那个。
    for op in PRIMITIVES:
        if op == "track":
            continue
        assert by[op] == base_by[op], op
    assert snap["ready"] == base["ready"] - 1


def test_disabled_missing_capability_is_counted_as_blocked() -> None:
    """被显式关掉的 missing 能力算 blocked（不是"硬件缺失"），开关状态要留痕。"""
    base = catalogue.runtime_snapshot()
    snap = catalogue.runtime_snapshot(
        settings={"PANOPTES_CAP_SEARCH_SPEECH": "off"})
    by = {entry["op"]: entry for entry in snap["tools"]}
    assert by["search_speech"]["blocked_by"] == "已关闭（PANOPTES_CAP_SEARCH_SPEECH）"
    assert snap["disabled"] == ["search_speech"]
    # search_speech is already degraded/blocked in the base snapshot (no speech
    # catalog yet), so disabling it changes the reason but not the totals.
    assert snap["blocked"] == base["blocked"]
    assert snap["missing"] == base["missing"]


def test_illegal_switch_value_does_not_hide_the_real_blocker() -> None:
    snap = catalogue.runtime_snapshot(
        has_index=True, has_vision=True, has_ocr=True, has_speech=True,
        settings={"PANOPTES_CAP_MEASURE": "nope"})
    by = {entry["op"]: entry for entry in snap["tools"]}
    assert by["measure"]["blocked_by"] != "已关闭（PANOPTES_CAP_MEASURE）"
    assert snap["disabled"] == []
    assert "measure" not in snap["disabled"]
