"""T060：压缩声明（033 FR-058）——结论优先、时间线按实体、台账最后压。

验收点不是"少了几条"，而是：

1. **不静默丢**：每层 `original/kept/dropped` 可逐条对账，`kept ∪ dropped == 全部`；
2. **优先级**：结论层先保、时间线层按实体公平轮转、台账层最后压且优先保有判据的条目；
3. **必须声明**：发生压缩时双语声明列出层、数量与回查方式；未压缩也要说明"全保留"；
4. **预算可配置**：总条目预算与单层上限都生效，`budget=0` 也照样声明。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import compress
from panoptes.agent.loop.state import InvestigationState


def findings(count: int = 5) -> list[dict]:
    return [{"finding_id": f"f{index}", "priority": count - index,
             "confidence": 0.9 - index * 0.1} for index in range(count)]


def timeline() -> dict[str, list[dict]]:
    return {
        "A": [{"event_id": f"a{index}", "t_start": float(index)} for index in range(3)],
        "B": [{"event_id": f"b{index}", "t_start": float(index)} for index in range(3)],
    }


def ledger() -> list[dict]:
    rows = []
    for index, (validity, t_end) in enumerate((("invalid", 9.0), ("valid", 2.0),
                                               ("valid", 8.0), ("invalid", 10.0))):
        rows.append({"instance_id": f"i{index}", "t_start": t_end - 1.0, "t_end": t_end,
                     "measurement": {"value": 0.0, "unit": "px",
                                     "method": "bbox_gap_pixel_heuristic",
                                     "validity": validity}})
    return rows


def _ids(layer: dict) -> set[str]:
    return set(layer["kept"]) | set(layer["dropped"])


# ---------------------------------------------------------------------------
# 基础：预算内不压缩也要声明
# ---------------------------------------------------------------------------
def test_no_compression_is_declared_too() -> None:
    result = compress.compress({"findings": findings(2), "timeline": timeline(),
                                "ledger": ledger()}, budget=50)

    assert result["compressed"] is False
    assert result["dropped_total"] == 0
    assert result["kept_total"] == result["original_total"] == 2 + 6 + 4
    for layer in result["layers"].values():
        assert layer["dropped"] == []
        assert layer["kept_count"] == layer["original"]
        assert "未压缩" in layer["reason_zh"] or "未触发压缩" in layer["reason_zh"]
    assert "未触发压缩" in result["summary_zh"]
    assert "no compression" in result["summary_en"]
    assert result["declarations_zh"] and result["declarations_en"]


def test_findings_take_priority_over_later_layers() -> None:
    result = compress.compress({"findings": findings(5), "timeline": timeline(),
                                "ledger": ledger()}, budget=3)

    assert result["compressed"] is True
    findings_layer = result["layers"]["findings"]
    assert findings_layer["kept"] == ["f0", "f1", "f2"]
    assert "结论优先" in findings_layer["reason_zh"]
    # 预算被结论层吃完：时间线与台账整层让位，但必须列明被压条目
    assert result["layers"]["timeline"]["kept"] == []
    assert result["layers"]["timeline"]["dropped_count"] == 6
    assert result["layers"]["ledger"]["kept"] == []
    assert result["layers"]["ledger"]["dropped_count"] == 4
    assert result["dropped_total"] == 12
    assert any("结论" in item and "压缩声明" in item for item in result["declarations_zh"])


# ---------------------------------------------------------------------------
# 时间线：按实体公平轮转
# ---------------------------------------------------------------------------
def test_timeline_is_selected_fairly_per_entity() -> None:
    result = compress.compress({"findings": [], "timeline": timeline(), "ledger": []},
                               budget=3)
    layer = result["layers"]["timeline"]

    # 轮转：A/B 各先保 1 条，再轮到 A 的第 2 条（实体 id 升序）
    assert layer["kept"] == ["a0", "b0", "a1"]
    assert layer["kept_count"] == 3 and layer["dropped_count"] == 3
    assert layer["dropped"] == ["a2", "b1", "b2"]
    assert "按实体" in layer["reason_zh"]
    assert "per entity" in layer["reason_en"]
    assert result["compressed_products"]["timeline"] == [
        {"event_id": "a0", "t_start": 0.0}, {"event_id": "b0", "t_start": 0.0},
        {"event_id": "a1", "t_start": 1.0},
    ]


def test_timeline_event_list_is_grouped_by_entity() -> None:
    events = [
        {"entity_id": "b", "event_id": "b1", "t_start": 2.0},
        {"entity_id": "a", "event_id": "a2", "t_start": 5.0},
        {"entity_id": "a", "event_id": "a1", "t_start": 1.0},
        {"event_id": "loose", "t_start": 0.5},
    ]
    result = compress.compress({"findings": [], "timeline": events, "ledger": []}, budget=10)
    layer = result["layers"]["timeline"]

    assert result["compressed"] is False
    # 事件列表按 entity_id 分组后回填；无序输入也要稳定
    assert set(layer["kept"]) == {"a1", "a2", "b1", "loose"}
    assert layer["dropped"] == []
    assert len(_ids(layer)) == 4


# ---------------------------------------------------------------------------
# 台账：最后压，优先保有判据的条目
# ---------------------------------------------------------------------------
def test_ledger_is_compressed_last_and_prefers_countable() -> None:
    result = compress.compress({"findings": [], "timeline": [], "ledger": ledger()},
                               budget=2)
    layer = result["layers"]["ledger"]

    # 可计数优先（i1 t=2、i2 t=8），无效判据的 i0/i3 压掉
    assert layer["kept"] == ["i2", "i1"]
    assert layer["dropped"] == ["i0", "i3"]
    assert "台账最后压" in layer["reason_zh"]
    assert "compressed last" in layer["reason_en"]
    assert result["compressed"] is True


def test_ledger_waits_behind_findings_and_timeline() -> None:
    result = compress.compress({"findings": findings(1), "timeline": timeline(),
                                "ledger": ledger()}, budget=3)
    assert result["layers"]["findings"]["kept"] == ["f0"]
    assert result["layers"]["timeline"]["kept_count"] == 2
    assert result["layers"]["ledger"]["kept"] == []
    assert result["layers"]["ledger"]["dropped_count"] == 4


# ---------------------------------------------------------------------------
# 预算配置与声明纪律
# ---------------------------------------------------------------------------
def test_budget_zero_drops_everything_with_declaration() -> None:
    result = compress.compress({"findings": findings(2), "timeline": timeline(),
                                "ledger": ledger()}, budget=0)

    assert result["compressed"] is True
    assert result["kept_total"] == 0
    assert result["original_total"] == result["dropped_total"] == 12
    assert result["budget"] == {"total": 0, "used": 0, "remaining": 0, "layer_caps": {}}
    for layer in result["layers"].values():
        assert layer["kept"] == []
        assert layer["dropped_count"] == layer["original"]
    assert "压缩已声明" in result["summary_zh"]
    assert "compression declared" in result["summary_en"]
    assert all("未保留" in item for item in result["declarations_zh"][:3])


def test_layer_caps_are_respected() -> None:
    result = compress.compress({"findings": findings(5), "timeline": timeline(),
                                "ledger": ledger()}, budget=10,
                               layer_caps={"findings": 1, "ledger": 2})

    assert result["layers"]["findings"]["kept"] == ["f0"]
    assert result["layers"]["ledger"]["kept_count"] == 2
    assert result["layers"]["timeline"]["kept_count"] == 6   # 时间线全保留（预算还够）
    assert result["budget"]["layer_caps"] == {"findings": 1, "ledger": 2}
    assert result["layers"]["findings"]["budget_allocated"] == 1
    assert result["budget"]["used"] == result["kept_total"] == 9


def test_no_item_vanishes_and_totals_reconcile() -> None:
    result = compress.compress({"findings": findings(5), "timeline": timeline(),
                                "ledger": ledger()}, budget=4)

    for name, layer in result["layers"].items():
        assert len(_ids(layer)) == layer["original"], name
        assert layer["kept_count"] + layer["dropped_count"] == layer["original"], name
        assert layer["kept_count"] == len(layer["kept"])
        assert layer["dropped_count"] == len(layer["dropped"])
        assert set(layer["kept"]).isdisjoint(set(layer["dropped"])), name
    assert result["original_total"] == result["kept_total"] + result["dropped_total"]
    assert result["budget"]["used"] == result["kept_total"]
    assert result["compressed"] is (result["dropped_total"] > 0)
    # 每一层有丢弃就一定要有声明的落点
    for name, layer in result["layers"].items():
        if layer["dropped"]:
            assert any(f"layers.{name}.dropped" in item for item in result["declarations_zh"])
            assert any(f"layers.{name}.dropped" in item for item in result["declarations_en"])
    assert result["notes_zh"] and result["notes_en"]
    assert any("不删除" in item for item in result["notes_zh"])
    assert any("not deleted" in item for item in result["notes_en"])


def test_compression_is_deterministic_regardless_of_input_order() -> None:
    first = compress.compress({"findings": findings(5), "timeline": timeline(),
                               "ledger": ledger()}, budget=5)
    shuffled = list(reversed(findings(5)))
    second = compress.compress({"findings": shuffled, "timeline": timeline(),
                                "ledger": ledger()}, budget=5)
    for name in ("findings", "timeline", "ledger"):
        assert first["layers"][name]["kept"] == second["layers"][name]["kept"], name
        assert first["layers"][name]["dropped"] == second["layers"][name]["dropped"], name


def test_accepts_investigation_state_and_handles_empty_layers() -> None:
    state = InvestigationState.new(question="q", lang="zh", video_id="v1", duration_s=10.0)
    state = state.evolve(findings=[{"finding_id": "f1", "priority": 3},
                                   {"finding_id": "f2", "priority": 1}])
    result = compress.compress(state, budget=1)
    assert result["layers"]["findings"]["kept"] == ["f1"]
    assert result["layers"]["timeline"]["original"] == 0
    assert result["layers"]["ledger"]["original"] == 0
    assert result["compressed"] is True

    empty = compress.compress({})
    assert empty["original_total"] == 0
    assert empty["compressed"] is False
    assert "未触发压缩" in empty["summary_zh"]


def test_validation_errors() -> None:
    with pytest.raises(ValueError, match="budget"):
        compress.compress({}, budget=-1)
    with pytest.raises(ValueError, match="budget"):
        compress.compress({}, budget=True)
    with pytest.raises(ValueError, match="layer_caps"):
        compress.compress({}, layer_caps={"unknown": 1})
    with pytest.raises(ValueError, match="order"):
        compress.compress({}, order=("findings", "timeline"))
    with pytest.raises(ValueError, match="Mapping"):
        compress.compress(["not", "a", "mapping"])
    with pytest.raises(ValueError, match="findings"):
        compress.compress({"findings": {"f1": {}}})
