"""T016：结构化能力缺口——缺哪个 op/端口/知识 + 一条可执行替代路径。"""

from __future__ import annotations

import json

from panoptes.agent.loop import gaps, service


def test_catalog_gap_is_structured_and_offers_direct_pass() -> None:
    gap = gaps.catalog_build_out_of_scope().to_dict()
    assert set(gap) == {"reason_code", "missing_op", "missing_port",
                        "missing_knowledge", "alternatives", "detail_zh", "detail_en"}
    assert gap["reason_code"] == "catalog_build_out_of_scope"
    assert gap["missing_op"] == "catalog_build"
    assert gap["missing_port"] == "catalog/build"
    assert gap["missing_knowledge"] == ""
    assert gap["detail_zh"] and gap["detail_en"]
    actions = {item["action"]: item for item in gap["alternatives"]}
    # 必须有一条**可执行**的替代路径，而不是只列一个不可用项。
    assert actions["direct_pass"]["available"] is True
    assert actions["build_catalog_first"]["available"] is False
    json.dumps(gap)  # 必须可 JSON 序列化（进 plan/API）


def test_catalog_fallback_plan_carries_gap() -> None:
    plan = {"mode": "build_index_first", "reason_code": "long_video_needs_catalog",
            "reason_zh": "先建档", "reason_en": "build first", "threshold_s": 300.0}
    degraded = service._catalog_fallback_plan(plan)
    assert degraded["mode"] == "direct"
    assert degraded["reason_code"] == "catalog_build_out_of_scope"
    assert degraded["capability_gap"]["missing_port"] == "catalog/build"
    assert degraded["capability_gap"]["alternatives"][0]["available"] is True


def test_op_not_wired_uses_registry_reason_and_alternative() -> None:
    gap = gaps.op_not_wired("measure").to_dict()
    assert gap["missing_op"] == "measure"
    assert gap["missing_port"] == "measure"
    # 原因必须来自唯一真相源（registry），不是这里另写一句。
    from panoptes.agent.tools import registry

    assert gap["detail_zh"] == registry.MISSING_REASON["measure"][0]
    assert gap["alternatives"][0]["available"] is True
    assert gap["alternatives"][0]["action"] == "sample_and_declare"


def test_op_not_wired_bilingual() -> None:
    gap = gaps.op_not_wired("track", lang="en").to_dict()
    assert gap["detail_en"] and "wired" in gap["detail_en"]
