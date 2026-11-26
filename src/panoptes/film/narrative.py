"""推断层：把「逐帧描述」升级成「影评式解说」的**结构化脊柱 + 一次成文**（040 T034）。

边界（写死在这里，也写进提示词）
--------------------------------
推断必须**有据可依、逐句可核**，只允许三类：
1. 人物延续（同一外观簇在不同时间出现）；
2. 关系推断（同场频次/时长 → "可能"是情侣/亲属）；
3. 叙事功能推断（这一幕在铺垫/冲突/转折/结局）。
禁止：编造人名、编造对白、无画面证据的因果链、人脸识别身份。

本模块分两半：
- `build_spine()`：**纯函数、零 token**，从索引行算结构化脊柱（角色/同场/幕/地点变化）；
- `build_narrate_prompt()` / `parse_act_anchors()`：一次 LLM 调用用的提示词与锚点解析。
模型调用留在平台/脚本进程里（本模块不碰凭证）。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Iterable

#: 脊柱上限（有界上下文，别把 483 场景全塞给模型）。
MAX_CHARACTERS = 20
SCENES_PER_ACT = 3
CO_PRESENCE_TOP = 5
MAX_ACT_ANCHORS = 60

_ACT_ANCHOR_RE = re.compile(r"\[act_(\d+)\]")

#: 地点粗分关键词（够用、可解释；不追求语义准确）。
_PLACE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("室内", ("室内", "屋内", "屋內", "房间", "卧室", "客厅", "大堂", "车厢", "牢房",
              "监狱", "审讯", "办公室", "室内景")),
    ("庭院", ("庭院", "院子", "院内", "院墙", "大门", "门口", "门前", "台阶", "廊", "院")),
    ("广场/街道", ("广场", "街", "集市", "人群", "闹市")),
    ("户外", ("野外", "户外", "草地", "河边", "河", "山", "树林", "林", "田", "土路",
              "路", "石", "墙", "废墟", "天空", "桥", "湖")),
)


def classify_place(place_zh: str) -> str:
    """把 `place_text_zh` 粗分成 `室内 / 庭院 / 广场街道 / 户外 / 未知`（关键词，零模型）。"""
    text = str(place_zh or "")
    for label, keywords in _PLACE_RULES:
        if any(keyword in text for keyword in keywords):
            return label
    return "未知"


def _label(char: dict) -> str:
    return str(char.get("label_zh") or char.get("label_en") or char.get("character_id") or "")


def _short_desc(char: dict) -> str:
    """已有 descriptive 标签的"主色调描述"部分（`角色01 · 偏暗中性色上衣` → 后者）。"""
    label = _label(char)
    return label.split("·", 1)[1].strip() if "·" in label else label


def _scene_place(scene: dict) -> str:
    return str(scene.get("place_zh") or scene.get("place_text_zh") or "")


def _scene_action(scene: dict) -> str:
    return str(scene.get("action_zh") or "")


def _t(scene: dict, key: str) -> float:
    return float(scene.get(key) or 0.0)


def _act_of_scene(scene: dict, acts: list[dict]) -> int:
    """场景 → 幕序号（1-based）；优先 scene.act_id，其次 acts[].scene_ids。"""
    act_id = str(scene.get("act_id") or "")
    for index, act in enumerate(acts, start=1):
        if act_id and str(act.get("act_id") or "") == act_id:
            return index
    scene_id = str(scene.get("scene_id") or "")
    for index, act in enumerate(acts, start=1):
        if scene_id in {str(s) for s in (act.get("scene_ids") or [])}:
            return index
    return 0


def build_spine(
    *,
    scenes: Iterable[dict],
    characters: Iterable[dict],
    appearances: Iterable[dict],
    acts: Iterable[dict],
    relations: Iterable[dict] = (),
    scenes_per_act: int = SCENES_PER_ACT,
    co_presence_top: int = CO_PRESENCE_TOP,
    max_characters: int = MAX_CHARACTERS,
) -> dict:
    """索引行 → 故事脊柱（`characters / co_presence / act_spine / location_shifts`）。

    空输入返回空结构（不抛错）——"这部片还没建索引"是状态，不是异常。
    """
    scene_rows = sorted((dict(s) for s in scenes), key=lambda s: _t(s, "t_start"))
    char_rows = {str(c.get("character_id") or ""): dict(c) for c in characters}
    act_rows = sorted((dict(a) for a in acts), key=lambda a: _t(a, "t_start"))
    act_of = {str(s.get("scene_id") or ""): _act_of_scene(s, act_rows) for s in scene_rows}
    scene_by_id = {str(s.get("scene_id") or ""): s for s in scene_rows}

    # ---- 角色：首次/末次/出现幕/频次/主色调描述 ----
    appearance_rows = [dict(a) for a in appearances]
    per_char: dict[str, dict] = {}
    for appearance in appearance_rows:
        char_id = str(appearance.get("character_id") or "")
        scene_id = str(appearance.get("scene_id") or "")
        if char_id not in char_rows or not scene_id:
            continue
        item = per_char.setdefault(char_id, {"times": [], "freq": 0, "acts": set()})
        item["times"].append(float(appearance.get("t_start") or 0.0))
        item["freq"] += 1
        act_index = act_of.get(scene_id, 0)
        if act_index:
            item["acts"].add(act_index)
    character_items = []
    for char_id, item in per_char.items():
        char = char_rows[char_id]
        character_items.append({
            "character_id": char_id,
            "label": _label(char),
            "descriptive": _short_desc(char),
            "first_seen": round(min(item["times"]), 3),
            "last_seen": round(max(item["times"]), 3),
            "acts": sorted(item["acts"]),
            "freq": item["freq"],
        })
    character_items.sort(key=lambda item: (-item["freq"], item["first_seen"]))
    character_items = character_items[:max(1, int(max_characters))]

    # ---- 同场最多的前 N 对（只用 CO_OCCURS，不跨关系类型混算）----
    co_pairs = []
    for relation in relations:
        if str(relation.get("rel_type") or "") != "CO_OCCURS":
            continue
        source = str(relation.get("source_id") or "")
        target = str(relation.get("target_id") or "")
        if source not in char_rows or target not in char_rows:
            continue
        co_pairs.append({
            "a": _label(char_rows[source]),
            "b": _label(char_rows[target]),
            "a_id": source, "b_id": target,
            "weight": round(float(relation.get("weight") or 0.0), 3),
        })
    co_pairs.sort(key=lambda item: (-item["weight"], item["a_id"], item["b_id"]))
    co_pairs = co_pairs[:max(0, int(co_presence_top))]

    # ---- 幕脊柱 ----
    act_spine = []
    previous_ids: set[str] = set()
    for index, act in enumerate(act_rows, start=1):
        scene_ids = [str(s) for s in (act.get("scene_ids") or [])]
        act_scene_rows = [scene_by_id[sid] for sid in scene_ids if sid in scene_by_id]
        if not act_scene_rows:
            act_scene_rows = [s for s in scene_rows if act_of.get(str(s.get("scene_id"))) == index]
        present: set[str] = set()
        for scene in act_scene_rows:
            for appearance in appearance_rows:
                if (str(appearance.get("scene_id") or "") == str(scene.get("scene_id"))
                        and str(appearance.get("character_id") or "") in char_rows):
                    present.add(str(appearance.get("character_id") or ""))
        representative = []
        if act_scene_rows:
            count = max(1, int(scenes_per_act))
            if len(act_scene_rows) <= count:
                picks = act_scene_rows
            else:
                step = (len(act_scene_rows) - 1) / max(1, count - 1)
                picks = [act_scene_rows[round(i * step)] for i in range(count)]
            for scene in picks:
                representative.append({
                    "scene_id": str(scene.get("scene_id") or ""),
                    "t_start": round(_t(scene, "t_start"), 3),
                    "t_end": round(_t(scene, "t_end"), 3),
                    "place": _scene_place(scene),
                    "action": _scene_action(scene)[:120],
                    "characters": sorted(
                        _label(char_rows[cid]) for cid in present
                        if any(str(a.get("character_id") or "") == cid
                               and str(a.get("scene_id") or "") == str(scene.get("scene_id"))
                               for a in appearance_rows)),
                })
        change = {
            "new": sorted(_label(char_rows[cid]) for cid in (present - previous_ids)),
            "gone": sorted(_label(char_rows[cid]) for cid in (previous_ids - present)),
        }
        act_spine.append({
            "act_index": index,
            "act_id": str(act.get("act_id") or ""),
            "t_start": round(_t(act, "t_start"), 3),
            "t_end": round(_t(act, "t_end"), 3),
            "scenes_total": len(act_scene_rows),
            "characters": sorted(_label(char_rows[cid]) for cid in present),
            "change": change,
            "representative_scenes": representative,
        })
        previous_ids = present

    # ---- 地点类型变化（相邻幕的"主导地点类型"）----
    location_shifts = []
    act_dominants = []
    for index, _act in enumerate(act_rows, start=1):
        acts_scenes = [s for s in scene_rows if act_of.get(str(s.get("scene_id"))) == index]
        counts = Counter(classify_place(_scene_place(s)) for s in acts_scenes)
        dominant = counts.most_common(1)[0][0] if counts else "未知"
        act_dominants.append(dominant)
    for index in range(1, len(act_dominants)):
        if act_dominants[index] != act_dominants[index - 1]:
            location_shifts.append({
                "from_act": index,
                "to_act": index + 1,
                "from": act_dominants[index - 1],
                "to": act_dominants[index],
            })

    return {
        "characters": character_items,
        "co_presence": co_pairs,
        "act_spine": act_spine,
        "location_shifts": location_shifts,
        "counts": {
            "characters": len(character_items),
            "acts": len(act_spine),
            "co_presence": len(co_pairs),
            "location_shifts": len(location_shifts),
        },
    }


def build_narrate_prompt(*, title: str, duration_s: float, spine: dict,
                         question: str = "", lang: str = "zh") -> str:
    """一次成文的提示词：三段结构 + 锚点硬要求 + 三类推断白名单 + 明示无对白。"""
    brief = json.dumps(spine, ensure_ascii=False, indent=1)
    if lang == "en":
        return (
            "You are writing a critic-style commentary for one film, strictly grounded in the "
            "index spine below. This film has NO dialogue and NO subtitle track; every inference "
            "is based on visuals only.\n"
            "HARD RULES:\n"
            "1. Only three inference kinds are allowed: character continuity, relation clues, "
            "narrative function. Mark every inference with the word \"Inference\" at the start.\n"
            "2. Every claim must carry an anchor `[scn_xxx h:mm:ss]` or `[act_N]`; delete claims "
            "without one.\n"
            "3. NO person names (never invent or infer names), NO dialogue/quotes, NO causal "
            "chains without visual evidence.\n"
            "4. Output exactly three sections with these titles: Seen / Inferred / Cannot judge.\n"
            "5. The third section must state at least: missing dialogue, missing ground truth, "
            "and that character clusters are appearance clusters, not identities.\n\n"
            "Index spine:\n" + brief + (
                f"\n\nExtra question: {question}" if question else "")
        )
    return (
        "你在为一部电影写影评式解说，但**只能依据下面这张索引脊柱**。"
        "本片无对白与字幕轨，以下推断仅基于画面。\n"
        "【硬性规则】\n"
        "1. 只允许三类推断：人物延续（同一外观簇在不同时间出现）、关系线索（同场频次）、"
        "叙事功能（这一幕在铺垫/冲突/转折/结局）。每条推断必须以「推断」二字开头。\n"
        "2. 每条论断必须带锚点，格式只有两种：`[scn_vxcw_00000000000000 0:00:42]`"
        "（场景 id + 开始时刻，**不要写字母 h**，也不要写成区间）或 `[act_N]`；"
        "没有锚点的句子删掉。\n"
        "3. 禁止人名（不得出现任何姓名/演员名，也不得把 cluster 编号写成名字）、禁止编造对白"
        "或引用台词、禁止没有画面证据的「因为…所以…」。\n"
        "4. 输出且只输出三段，标题逐字为：一、看到的；二、推断的；三、无法判断的。\n"
        "5. 第一段只能是画面上看得到的动作/地点，**不得出现「推断」二字**；"
        "第二段每一条都必须以「推断」开头；第三段必须至少写一条：缺对白转写、缺人工 GT、"
        "外观簇不等于身份；三段都不得省略。\n"
        "6. 用中文自然语言写，不要直接输出 `freq`/`weight`/`acts` 这类字段名；"
        "幕次写「第N幕」，锚点仍用 `[act_N]`。\n\n"
        "索引脊柱：\n" + brief + (
            f"\n\n额外问题：{question}" if question else "")
    )


def parse_act_anchors(answer: str, acts: Iterable[dict]) -> list[dict]:
    """从回答里解析 `[act_N]` 锚点（只保留存在的幕序号）。"""
    valid = {index for index, _ in enumerate(acts, start=1)}
    seen: list[dict] = []
    for match in _ACT_ANCHOR_RE.finditer(str(answer or "")):
        index = int(match.group(1))
        if index in valid and index <= MAX_ACT_ANCHORS:
            item = {"act_index": index}
            if item not in seen:
                seen.append(item)
    return seen
