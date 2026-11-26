"""030 T063：SOP 五问文本必须由 IR 生成（双语、不臆造结论）。"""

from __future__ import annotations

import pytest

from panoptes.agent.playbook.text import GENERATOR, SECTIONS, render_text
from panoptes.scenario.playbooks.schema import PackFlow

from playbook_helpers import flow, node, payload


def test_text_has_five_sop_questions_in_both_languages():
    source = flow()
    zh = render_text(source, "zh")
    for heading in ("什么场景", "怎么做", "结论上限与证据", "出问题怎么办", "监控与停机"):
        assert heading in zh
    en = render_text(source, "en")
    for heading in ("What scene", "How to run it", "Claim ceiling and evidence",
                    "What happens on failure", "Monitoring and stop conditions"):
        assert heading in en
    # 标题带 flow_id@version，便于引用到具体 IR；生成器标识可回溯
    assert "demo.events@1.0.0" in zh
    assert GENERATOR in zh
    assert GENERATOR in en


def test_text_follows_dependency_order_and_ir_values():
    source = flow()
    text = render_text(source, "zh")
    positions = [text.index(item) for item in
                 ("1. input", "2. scope", "3. skill", "4. evidence", "5. claim", "6. report")]
    assert positions == sorted(positions)
    # 文案来自 IR 字段，而不是文本层写死
    assert "先测量再定性" in text
    assert "事件有测量值" in text
    assert "结论上限：confirmed" in text
    assert "覆盖下限：精看" in text
    assert "degrade" in text and "mark suspected" in text


def test_missing_fields_are_reported_as_undeclared_not_invented():
    data = payload()
    node(data, "skill").pop("rationale")
    node(data, "claim").pop("acceptance")
    source = PackFlow.model_validate(data)
    text = render_text(source, "zh")
    assert "为什么先做：（未声明）" in text
    assert "做完的标准：（未声明）" in text
    # 没有失败处置的节点必须诚实列出，不能默认成“成功”
    assert "未声明失败处置的节点" in text


def test_known_limits_come_from_ir():
    text = render_text(flow(), "zh")
    assert "单段视频" in text
    assert "GT 引用：未标注" in text
    empty = flow(provenance={"source": "", "confidence": "unknown", "gt_ref": "",
                             "known_limits": []})
    assert "（IR 未声明已知局限）" in render_text(empty, "zh")


def test_sections_are_filters_over_the_same_render():
    source = flow()
    section_text = render_text(source, "zh", "scene")
    assert "## 什么场景" in section_text
    assert "## 怎么做" not in section_text
    for section in SECTIONS:
        part = render_text(source, "zh", section)
        assert part.strip()
        assert part.endswith("\n")
        if section != "all":
            assert len(part) < len(render_text(source, "zh"))
    with pytest.raises(ValueError):
        render_text(source, "zh", "bogus")


def test_text_is_deterministic_and_tracks_ir_changes():
    first = render_text(flow(), "zh")
    assert first == render_text(flow(), "zh")
    data = payload()
    node(data, "skill")["rationale"] = {"zh": "先测量再定性（已改写）", "en": "Measure first (edited)"}
    edited = render_text(PackFlow.model_validate(data), "zh")
    assert edited != first
    assert "已改写" in edited
    # 英文面取 en，不回退中文
    en = render_text(PackFlow.model_validate(data), "en")
    assert "Measure first (edited)" in en
    assert "先测量再定性" not in en


def test_no_domain_conclusion_is_hardcoded():
    """文本层不得自带领域结论：换一份 IR，旧领域词不应出现。"""
    text = render_text(flow(), "zh")
    # demo IR 只提到“碰撞”示例问法；其它领域词不该凭空出现
    assert text.count("碰撞") == 1
    assert "逆行" not in text and "水位" not in text
    data = payload()
    data["display_name"] = {"zh": "水质水位巡检", "en": "Water level patrol"}
    data["description"] = {"zh": "水位超过警戒线时给出疑似结论", "en": "Suspected when above the mark"}
    swapped = render_text(PackFlow.model_validate(data), "zh")
    assert "水质水位巡检" in swapped
    assert "水位超过警戒线时给出疑似结论" in swapped
