"""040 问答纯逻辑：有界上下文 / 引用解析 / 结构化降级（`film/qa.py`）。

这些函数被平台 API 与本地工作台脚本共用；测试它们比测 HTTP 更能保证
"两边同一套口径"（提示词、引用格式、降级形状）。
"""

from __future__ import annotations

from panoptes.film import qa


def _records() -> list[dict]:
    return [
        {"scene_id": "scn_a", "t_start": 0.0, "t_end": 10.0, "place_zh": "戏台",
         "place_inferred": True, "action_zh": "人物走动", "characters": ["角色01"],
         "evidence": "film/x/frames/kf_00000.jpg"},
        {"scene_id": "scn_b", "t_start": 600.0, "t_end": 620.0, "place_zh": "院子",
         "place_inferred": True, "action_zh": "两人交谈", "characters": ["角色02"],
         "evidence": ""},
        {"scene_id": "scn_c", "t_start": 900.0, "t_end": 920.0, "place_zh": "河边",
         "place_inferred": False, "action_zh": "唱歌", "characters": ["角色03"],
         "evidence": "film/x/frames/kf_00003.jpg"},
    ]


def _acts() -> list[dict]:
    return [
        {"act_id": "act_x_0000", "t_start": 0.0, "t_end": 400.0,
         "scene_ids": ["scn_a"]},
        {"act_id": "act_x_0001", "t_start": 400.0, "t_end": 1000.0,
         "scene_ids": ["scn_b", "scn_c"]},
    ]


def test_time_cue_selects_overlapping_scene():
    picked = qa.select_context(_records(), _acts(), "第 10 分钟发生了什么", limit=30)
    assert [s["scene_id"] for s in picked] == ["scn_b"]


def test_second_cue_and_act_cue():
    assert [s["scene_id"] for s in qa.select_context(_records(), _acts(), "620 秒", limit=30)] == ["scn_b"]
    assert [s["scene_id"] for s in qa.select_context(_records(), _acts(), "第 1 幕", limit=30)] == ["scn_a"]


def test_keyword_and_character_match():
    assert [s["scene_id"] for s in qa.select_context(_records(), _acts(), "唱歌", limit=30)] == ["scn_c"]
    picked = {s["scene_id"] for s in qa.select_context(_records(), _acts(), "角色02", limit=30)}
    assert "scn_b" in picked, "角色名至少应命中该角色所在的场景"


def test_no_hit_falls_back_to_first_scenes_and_respects_limit():
    picked = qa.select_context(_records(), _acts(), "完全无关的问题", limit=2)
    assert [s["scene_id"] for s in picked] == ["scn_a", "scn_b"]
    assert len(qa.select_context(_records(), _acts(), "", limit=99)) == 3


def test_prompt_requires_citation_and_forbids_invention():
    prompt = qa.build_prompt(title="t", duration_s=1000.0, picked=_records()[:1],
                             question="谁在走动？")
    assert "[scn_xxx 0:12:03–0:12:41]" in prompt
    assert "不得编造" in prompt
    assert "索引里没有这条" in prompt
    assert "scn_a 0:00:00–0:00:10" in prompt
    assert "证据帧=film/x/frames/kf_00000.jpg" in prompt

    english = qa.build_prompt(title="t", duration_s=1000.0, picked=_records()[:1],
                              question="who?", lang="en")
    assert "must cite" in english and "the index does not contain this" in english


def test_parse_citations_returns_seconds_and_drops_unknown():
    text = "结论。[scn_b 0:10:00–0:10:20] 另见 [scn_a 0:00:00–0:00:10]，还有 [scn_z 0:00:00–0:00:01]"
    citations = qa.parse_citations(text, _records())
    assert citations == [
        {"scene_id": "scn_b", "t_start": 600.0, "t_end": 620.0},
        {"scene_id": "scn_a", "t_start": 0.0, "t_end": 10.0},
    ]
    assert qa.parse_citations("无引用", _records()) == []
    # 只写开始时刻（真实网关常见写法）→ 区间取场景结束时间
    single = qa.parse_citations("见 [scn_b 0:10:00]", _records())
    assert single == [{"scene_id": "scn_b", "t_start": 600.0, "t_end": 620.0}]
    # 兼容模型误写的 h: 前缀
    tolerant = qa.parse_citations("见 [scn_a h:0:00:00]", _records())
    assert tolerant == [{"scene_id": "scn_a", "t_start": 0.0, "t_end": 10.0}]


def test_scene_records_normalizes_store_rows_and_frames():
    scenes = [{"scene_id": "scn_a", "t_start": 0, "t_end": 10, "place_text_zh": "戏台",
               "place_inferred": 1, "action_zh": "走动"}]
    characters = [{"character_id": "chr_01", "label_zh": "角色01"}]
    appearances = [{"scene_id": "scn_a", "character_id": "chr_01",
                    "evidence_frames": [{"frame": "film/x/frames/kf_00000.jpg",
                                         "x": 1, "y": 2, "w": 3, "h": 4,
                                         "frame_w": 320, "frame_h": 180}]}]
    records = qa.scene_records(scenes, characters, appearances)
    assert records[0]["place_zh"] == "戏台"
    assert records[0]["place_inferred"] is True
    assert records[0]["characters"] == ["角色01"]
    assert records[0]["evidence"] == "film/x/frames/kf_00000.jpg"


def test_degraded_payload_has_empty_answer_and_bilingual_error():
    payload = qa.degraded_payload(
        "model_unavailable", lang="zh",
        error_zh="模型档案不可用。", error_en="Model unavailable.")
    assert payload["ok"] is False
    assert payload["answer"] == "" and payload["citations"] == []
    assert payload["degraded"] == "model_unavailable"
    assert payload["error"] == "模型档案不可用。"
    assert payload["error_en"] == "Model unavailable."
    assert qa.MAX_CONTEXT_SCENES == 30
