"""040 推断层：故事脊柱（纯函数、零 token）。

覆盖任务书要求的三块结构 + 两个易错判定：
- 每幕"新出现/消失"的角色（相邻幕对比，第一幕全算新出现）；
- 地点粗分（户外↔室内等，关键词，不用模型）；
- 空输入返回空结构而不是抛错（"没建索引"是状态，不是异常）。
"""

from __future__ import annotations

from panoptes.film import narrative


def _rows():
    scenes = [
        {"scene_id": "scn_1", "t_start": 0.0, "t_end": 10.0, "act_id": "act_1",
         "place_text_zh": "野外草地", "action_zh": "一人提篮走过"},
        {"scene_id": "scn_2", "t_start": 10.0, "t_end": 20.0, "act_id": "act_1",
         "place_text_zh": "河边土路", "action_zh": "两人交谈"},
        {"scene_id": "scn_3", "t_start": 600.0, "t_end": 610.0, "act_id": "act_2",
         "place_text_zh": "室内房间", "action_zh": "一男一女对坐"},
        {"scene_id": "scn_4", "t_start": 610.0, "t_end": 620.0, "act_id": "act_2",
         "place_text_zh": "庭院门口", "action_zh": "女子走出门"},
    ]
    characters = [
        {"character_id": "c1", "label_zh": "角色01 · 偏暗中性色上衣"},
        {"character_id": "c2", "label_zh": "角色02 · 浅色长衫"},
    ]
    appearances = [
        {"character_id": "c1", "scene_id": "scn_1", "t_start": 1.0},
        {"character_id": "c1", "scene_id": "scn_3", "t_start": 601.0},
        {"character_id": "c2", "scene_id": "scn_2", "t_start": 11.0},
        {"character_id": "c2", "scene_id": "scn_3", "t_start": 602.0},
    ]
    acts = [
        {"act_id": "act_1", "t_start": 0.0, "t_end": 20.0, "scene_ids": ["scn_1", "scn_2"]},
        {"act_id": "act_2", "t_start": 600.0, "t_end": 620.0,
         "scene_ids": ["scn_3", "scn_4"]},
    ]
    relations = [
        {"source_id": "c1", "target_id": "c2", "rel_type": "CO_OCCURS", "weight": 12.0},
        {"source_id": "c1", "target_id": "c2", "rel_type": "SAME_SHOT", "weight": 9.0},
    ]
    return scenes, characters, appearances, acts, relations


def test_spine_has_three_blocks_and_character_continuity():
    scenes, characters, appearances, acts, relations = _rows()
    spine = narrative.build_spine(scenes=scenes, characters=characters,
                                  appearances=appearances, acts=acts,
                                  relations=relations)

    assert set(spine) >= {"characters", "co_presence", "act_spine", "location_shifts"}
    by_id = {c["character_id"]: c for c in spine["characters"]}
    assert by_id["c1"]["first_seen"] == 1.0
    assert by_id["c1"]["last_seen"] == 601.0, "跨幕延续要能从 first/last 看出来"
    assert by_id["c1"]["acts"] == [1, 2]
    assert by_id["c1"]["freq"] == 2
    assert by_id["c1"]["descriptive"] == "偏暗中性色上衣", "只复用既有 descriptive 标签"

    assert spine["co_presence"][0]["weight"] == 12.0, "同场只取 CO_OCCURS，不混 SAME_SHOT"
    assert len(spine["co_presence"]) == 1


def test_act_change_new_and_gone():
    scenes, characters, appearances, acts, relations = _rows()
    spine = narrative.build_spine(scenes=scenes, characters=characters,
                                  appearances=appearances, acts=acts,
                                  relations=relations)
    first, second = spine["act_spine"]

    assert first["change"]["new"] and not first["change"]["gone"]
    assert second["change"]["gone"] == [], "c1/c2 第二幕都在"
    assert second["change"]["new"] == [], "没有新角色"

    # 去掉 c2 在第二幕的出场后，第二幕应判为 c2 消失
    trimmed = [a for a in appearances if a["scene_id"] != "scn_3" or a["character_id"] != "c2"]
    spine2 = narrative.build_spine(scenes=scenes, characters=characters,
                                   appearances=trimmed, acts=acts, relations=relations)
    assert spine2["act_spine"][1]["change"]["gone"] == ["角色02 · 浅色长衫"]


def test_act_spine_representative_scenes_bounded():
    scenes, characters, appearances, acts, relations = _rows()
    spine = narrative.build_spine(scenes=scenes, characters=characters,
                                  appearances=appearances, acts=acts,
                                  relations=relations)
    for act in spine["act_spine"]:
        assert 1 <= len(act["representative_scenes"]) <= narrative.SCENES_PER_ACT
        for scene in act["representative_scenes"]:
            assert {"scene_id", "t_start", "t_end", "place", "action"} <= set(scene)


def test_location_shift_detected():
    scenes, characters, appearances, acts, relations = _rows()
    spine = narrative.build_spine(scenes=scenes, characters=characters,
                                  appearances=appearances, acts=acts,
                                  relations=relations)
    shifts = spine["location_shifts"]
    assert shifts, "第一幕户外、第二幕室内，应检出地点类型变化"
    assert shifts[0]["from_act"] == 1 and shifts[0]["to_act"] == 2
    assert shifts[0]["from"] == "户外" and shifts[0]["to"] in ("室内", "庭院")


def test_classify_place_keywords():
    assert narrative.classify_place("室内房间") == "室内"
    assert narrative.classify_place("中式庭院及房屋门前（推断）") == "庭院"
    assert narrative.classify_place("野外草地与河边") == "户外"
    assert narrative.classify_place("广场人群") == "广场/街道"
    assert narrative.classify_place("") == "未知"


def test_empty_input_is_empty_not_error():
    spine = narrative.build_spine(scenes=[], characters=[], appearances=[],
                                  acts=[], relations=[])
    assert spine["characters"] == []
    assert spine["co_presence"] == []
    assert spine["act_spine"] == []
    assert spine["location_shifts"] == []
    assert spine["counts"] == {"characters": 0, "acts": 0, "co_presence": 0,
                               "location_shifts": 0}
