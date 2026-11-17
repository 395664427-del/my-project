"""T013：能力目录必须与既有真相源一致（不是第四张表）。"""

from __future__ import annotations

from panoptes.agent.loop import catalogue
from panoptes.agent.roles.catalog import PRIMITIVE_SPECS, role_ops
from panoptes.agent.tools import PRIMITIVES
from panoptes.agent.tools import registry


def test_catalog_is_consistent() -> None:
    catalogue.assert_consistency()
    assert catalogue.health() == {
        "declared": 13, "documented": 13, "status_known": 13,
        "domain_known": 13, "layer_known": 13,
    }


def test_status_and_reason_come_from_registry() -> None:
    for entry in catalogue.catalog():
        op = entry["op"]
        assert entry["status"] == registry.STATUS[op]
        if entry["status"] == "missing":
            assert entry["missing_reason"] == registry.MISSING_REASON[op][0]
        else:
            assert entry["missing_reason"] == ""


def test_every_op_has_four_elements() -> None:
    for entry in catalogue.catalog():
        assert entry["capability"], entry
        assert entry["input"], entry
        assert entry["cannot"], entry
        assert entry["cost_unit"] in ("zero_token", "frames", "tokens", "cpu_s", "unknown"), entry
        assert entry["layer"] in ("free_signal", "measurement", "semantic", "orchestration")
        assert isinstance(entry["coverage"], list)


def test_projection_matches_role_subset() -> None:
    for role in ("investigator", "verifier", "examiner"):
        ops = {e["op"] for e in catalogue.projection(role)}
        assert ops == set(role_ops(role))


def test_runtime_snapshot_reports_gaps_not_silence() -> None:
    snap = catalogue.runtime_snapshot(
        has_index=False, has_vision=False, has_ocr=False, has_speech=False)
    by = {e["op"]: e for e in snap["tools"]}
    assert by["skim"]["blocked_by"].startswith("未建索引")
    assert by["focus"]["blocked_by"].startswith("未配置视觉档案")
    # read_text 已 degraded（T113），但本轮没有 OCR/视觉档案 → 仍要说明缺什么。
    assert by["read_text"]["blocked_by"] == "OCR 未接入"
    # search_speech 已接只读目录，但当前没有音频产物：运行时缺口优先于
    # MISSING_REASON（后者只描述“未接线”能力）。
    assert by["search_speech"]["status"] == "degraded"
    assert by["search_speech"]["blocked_by"] == "本版本没有音频管线"
    assert by["focus"]["available"] is False
    # missing 原语即使素材齐全也不可用
    full = catalogue.runtime_snapshot(
        has_index=True, has_vision=True, has_ocr=True, has_speech=True)["tools"]
    assert {e["op"] for e in full if e["status"] == "missing"} == {
        op for op in PRIMITIVES if registry.STATUS[op] == "missing"}


def test_by_op_and_unknown() -> None:
    assert catalogue.by_op("measure")["op"] == "measure"
    assert catalogue.by_op("no_such_op") is None


def test_primitive_specs_cover_every_op() -> None:
    assert set(PRIMITIVE_SPECS) == set(PRIMITIVES)
