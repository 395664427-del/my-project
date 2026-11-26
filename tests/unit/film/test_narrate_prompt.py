"""040 推断层：影评式解说的提示词约束（一次成文）。

这些断言是"防越界"的硬门：三段结构、无对白声明、禁人名/对白/无锚点因果、
锚点格式、脊柱有界。改提示词时如果删掉任何一条，这里会红。
"""

from __future__ import annotations

from panoptes.film import narrative


def _spine() -> dict:
    return narrative.build_spine(
        scenes=[{"scene_id": "scn_1", "t_start": 0.0, "t_end": 10.0, "act_id": "act_1",
                 "place_text_zh": "野外草地", "action_zh": "一人提篮走过"}],
        characters=[{"character_id": "c1", "label_zh": "角色01 · 偏暗中性色上衣"}],
        appearances=[{"character_id": "c1", "scene_id": "scn_1", "t_start": 1.0}],
        acts=[{"act_id": "act_1", "t_start": 0.0, "t_end": 10.0, "scene_ids": ["scn_1"]}],
        relations=[],
    )


def test_prompt_has_three_sections_and_no_dialogue_notice():
    prompt = narrative.build_narrate_prompt(
        title="测试片", duration_s=10.0, spine=_spine(), question="这部片讲了什么？")

    assert "一、看到的" in prompt
    assert "二、推断的" in prompt
    assert "三、无法判断的" in prompt
    assert "无对白与字幕轨" in prompt
    assert "推断仅基于画面" in prompt


def test_prompt_forbids_names_dialogue_and_unanchored_causality():
    prompt = narrative.build_narrate_prompt(
        title="测试片", duration_s=10.0, spine=_spine())

    assert "禁止人名" in prompt
    assert "禁止编造对白" in prompt
    assert "没有画面证据" in prompt
    assert "[scn_vxcw_00000000000000 0:00:42]" in prompt
    assert "[act_N]" in prompt
    assert "每条推断必须以「推断」二字开头" in prompt
    assert "没有锚点的句子删掉" in prompt
    assert "缺对白转写" in prompt and "外观簇不等于身份" in prompt


def test_prompt_embeds_bounded_spine_json():
    spine = _spine()
    prompt = narrative.build_narrate_prompt(
        title="测试片", duration_s=10.0, spine=spine)
    assert '"characters"' in prompt and "角色01 · 偏暗中性色上衣" in prompt
    assert '"act_spine"' in prompt and '"co_presence"' in prompt
    assert len(prompt) < 20000, "脊柱必须有界，不能把全片场景塞进提示词"


def test_english_prompt_has_same_guards():
    prompt = narrative.build_narrate_prompt(
        title="t", duration_s=10.0, spine=_spine(), lang="en")
    assert "Seen / Inferred / Cannot judge" in prompt
    assert "NO dialogue" in prompt
    assert 'word "Inference"' in prompt
    assert "NO person names" in prompt
    assert "[scn_xxx h:mm:ss]" in prompt and "[act_N]" in prompt  # 英文版保留占位符写法


def test_parse_act_anchors_filters_unknown():
    acts = [{"act_id": "a1"}, {"act_id": "a2"}]
    answer = "推断… [act_1] 再看 [act_9] 与 [act_2]"
    anchors = narrative.parse_act_anchors(answer, acts)
    assert anchors == [{"act_index": 1}, {"act_index": 2}]
