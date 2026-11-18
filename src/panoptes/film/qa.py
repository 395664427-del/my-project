"""电影索引问答：**有界上下文 + 可解析引用 + 诚实降级**（040 T026b）。

为什么单独一个模块而不是塞进 HTTP 处理
------------------------------------
平台 API（`platform/film_api.py`）与本地工作台脚本（`scripts/film_studio_server.py`）都要
做同一件事：从索引里挑 ≤N 个相关场景 → 拼提示词 → 解析回答里的引用 → 给证据帧。
两套实现会慢慢漂移（一边改了提示词、另一边没改），所以这里放**纯函数**，
两边都调；模型调用（网关/密钥）留在各自进程里，本模块不碰凭证。

诚实边界（写进提示词，也写进响应）
--------------------------------
- 记录里**地点是推断**、**无对白转写**、**无人工 GT**；回答只能依据记录，不得编造；
- 每条要点必须带 `[scn_xxx h:mm:ss–h:mm:ss]` 引用；记录不足要写「索引里没有这条」；
- 模型不可用/超时由调用方返回 `ok:false + degraded`，**不拿一段编的回答兜底**。
"""

from __future__ import annotations

import re
from typing import Iterable

#: 默认取多少个场景进上下文（场景卡很贵，14 个约 1.5–2k token）。
DEFAULT_CONTEXT_SCENES = 14
#: 上限：防止"给我全部 483 个场景"把上下文撑爆。
MAX_CONTEXT_SCENES = 30
#: 问题长度上限（超长问题更像粘贴文档，不是指令）。
MAX_QUESTION_CHARS = 1000
#: 每轮回答最多回几个证据帧 URL。
MAX_EVIDENCE = 6

#: 锚点格式：`[scn_xxx 0:12:03]`（开始时刻）或带区间 `[scn_xxx 0:12:03–0:12:41]`；
#: 兼容模型偶发写出的 `h:0:12:03`（字母 h 是格式占位符，不是真值）。
_CITATION_RE = re.compile(
    r"\[(scn_[A-Za-z0-9_]+)\s*(?:h:)?([0-9]{1,2}:[0-9]{2}:[0-9]{2})"
    r"(?:\s*[–—\-]\s*(?:h:)?([0-9]{1,2}:[0-9]{2}:[0-9]{2}))?\]")
_HMS_RE = re.compile(r"^([0-9]{1,2}):([0-9]{2}):([0-9]{2})$")
_TIME_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(分钟|分|秒|min|s)")
_ACT_RE = re.compile(r"第\s*(\d+)\s*幕")
_TOKEN_RE = re.compile(r"[\u4e00-\u9fa5]{2,}")
#: 概览类问法：改取"每幕 2–3 场"，而不是片头 N 场。
_OVERVIEW_RE = re.compile(r"总结|概述|讲什么|讲了什么|故事|大概|整体|解说|剧情")


def hms(seconds: float) -> str:
    """秒 → `h:mm:ss`（回答里的引用格式）。"""
    total = int(round(float(seconds or 0.0)))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def parse_hms(value: str) -> float | None:
    match = _HMS_RE.match(str(value or "").strip())
    if not match:
        return None
    hours, minutes, seconds = (int(part) for part in match.groups())
    return float(hours * 3600 + minutes * 60 + seconds)


def scene_records(
    scenes: Iterable[dict],
    characters: Iterable[dict] = (),
    appearances: Iterable[dict] = (),
) -> list[dict]:
    """索引行 → 统一场景记录（store 行与导出 JSON 行都能吃）。

    每条记录字段：`scene_id / t_start / t_end / place_zh / place_inferred /
    action_zh / action_en / characters(标签列表) / evidence(相对 var/ 的第一张证据帧)`。
    """
    labels = {str(c.get("character_id") or ""): str(c.get("label_zh") or "")
              for c in characters}
    cast: dict[str, list[str]] = {}
    frames: dict[str, str] = {}
    for appearance in appearances:
        scene_id = str(appearance.get("scene_id") or "")
        if not scene_id:
            continue
        character_id = str(appearance.get("character_id") or "")
        label = labels.get(character_id) or character_id
        if label and label not in cast.setdefault(scene_id, []):
            cast[scene_id].append(label)
        for evidence in appearance.get("evidence_frames") or []:
            if not isinstance(evidence, dict):
                continue
            frame = str(evidence.get("frame") or "")
            if frame and scene_id not in frames:
                frames[scene_id] = frame
                break
    records: list[dict] = []
    for scene in scenes:
        scene_id = str(scene.get("scene_id") or "")
        records.append({
            "scene_id": scene_id,
            "t_start": round(float(scene.get("t_start") or 0.0), 3),
            "t_end": round(float(scene.get("t_end") or 0.0), 3),
            "place_zh": str(scene.get("place_zh") or scene.get("place_text_zh") or ""),
            "place_inferred": bool(scene.get("place_inferred")
                                   if "place_inferred" in scene
                                   else int(scene.get("place_inferred") or 0)),
            "action_zh": str(scene.get("action_zh") or ""),
            "action_en": str(scene.get("action_en") or ""),
            "characters": list(scene.get("characters") or cast.get(scene_id, [])),
            "evidence": str(scene.get("evidence") or frames.get(scene_id) or ""),
        })
    return records


def is_overview_question(question: str) -> bool:
    """是否是"整片/故事"类概览问题。"""
    return bool(_OVERVIEW_RE.search(str(question or "")))


def overview_context(records: list[dict], acts: list[dict], limit: int) -> list[dict]:
    """概览分支：从每幕取 2–3 个代表场景（按幕内均匀取），总量 ≤ limit。

    为什么不是"片头 N 个"：问"这部片讲了什么"时，片头 14 个场景通常只覆盖第一幕，
    模型只能描述开场；按幕均匀取样才能看到结构。抽样仍是**有界且可解释**的，
    不是语义检索。
    """
    by_id = {str(scene.get("scene_id")): scene for scene in records}
    ordered_acts = sorted(acts, key=lambda act: float(act.get("t_start") or 0.0))
    if not ordered_acts:
        return []
    per_act = max(2, min(3, int(limit) // max(1, len(ordered_acts))))
    picked: list[dict] = []
    seen: set[str] = set()
    for act in ordered_acts:
        scenes = [by_id[str(sid)] for sid in (act.get("scene_ids") or []) if str(sid) in by_id]
        if not scenes:
            continue
        picks = scenes[:per_act]
        if len(scenes) > per_act:
            step = (len(scenes) - 1) / max(1, per_act - 1)
            picks = [scenes[round(i * step)] for i in range(per_act)]
        for scene in picks:
            scene_id = str(scene.get("scene_id"))
            if scene_id not in seen and len(picked) < limit:
                seen.add(scene_id)
                picked.append(scene)
    return picked


def select_context(
    records: list[dict],
    acts: list[dict],
    question: str,
    *,
    limit: int = DEFAULT_CONTEXT_SCENES,
) -> list[dict]:
    """粗检索（可解释、零模型）：概览 → 时间词 → 幕 → 关键词/角色名；无命中取片头 N 个。"""
    limit = max(1, min(int(limit or DEFAULT_CONTEXT_SCENES), MAX_CONTEXT_SCENES))
    text = str(question or "")
    if is_overview_question(text):
        overview = overview_context(records, acts, limit)
        if overview:
            return overview
    picked: list[dict] = []
    seen: set[str] = set()

    def _add(scene: dict) -> None:
        scene_id = str(scene.get("scene_id") or "")
        if scene_id and scene_id not in seen and len(picked) < limit:
            seen.add(scene_id)
            picked.append(scene)

    for match in _TIME_RE.finditer(text):
        value = float(match.group(1))
        unit = match.group(2)
        target = value * 60 if unit in ("分钟", "分", "min") else value
        for scene in records:
            if float(scene["t_start"]) - 20 <= target <= float(scene["t_end"]) + 20:
                _add(scene)
    for match in _ACT_RE.finditer(text):
        index = int(match.group(1)) - 1
        if 0 <= index < len(acts):
            wanted = {str(s) for s in (acts[index].get("scene_ids") or [])}
            for scene in records:
                if str(scene.get("scene_id")) in wanted:
                    _add(scene)
    tokens = _TOKEN_RE.findall(text)
    if tokens:
        for scene in records:
            blob = (f"{scene.get('place_zh') or ''} {scene.get('action_zh') or ''} "
                    f"{' '.join(scene.get('characters') or [])}")
            if any(token in blob for token in tokens):
                _add(scene)
    if not picked:
        for scene in records[:limit]:
            _add(scene)
    return picked[:limit]


def context_block(picked: list[dict]) -> str:
    """把场景记录拼成提示词里的"记录"段（带证据帧路径）。"""
    lines: list[str] = []
    for scene in picked:
        who = "、".join(scene.get("characters") or []) or "无角色"
        place = scene.get("place_zh") or "未知"
        if scene.get("place_inferred"):
            place += "（推断）"
        lines.append(
            f"- {scene['scene_id']} {hms(scene['t_start'])}–{hms(scene['t_end'])} | "
            f"地点={place} | 在做什么={scene.get('action_zh') or '未出卡'} | "
            f"在场={who} | 证据帧={scene.get('evidence') or '无'}")
    return "\n".join(lines)


def build_prompt(*, title: str, duration_s: float, picked: list[dict],
                 question: str, lang: str = "zh") -> str:
    """写死"只能依据记录、必须引用、不足就说没有"的提示词。"""
    if lang == "en":
        return (
            "You are a film narrative index assistant. The records below come from a real "
            "index: places are model-inferred, there is no dialogue transcription and no "
            "human ground truth. Answer ONLY from these records; never invent times, places "
            "or people. Requirements: (1) one-sentence conclusion first; (2) 1–4 bullet "
            "points; (3) every bullet must cite a scene in the exact form "
            "`[scn_xxx 0:12:03–0:12:41]`; (4) if the records are insufficient, say "
            "\"the index does not contain this\" and state what is missing.\n\n"
            f"Film: {title} ({hms(duration_s)})\nUser request: {question}\n\nRecords:\n"
            f"{context_block(picked)}")
    return (
        "你是一个视频叙事索引助手。下面是从真实索引里取到的场景记录（地点为模型推断，"
        "无对白转写、无人工标注 GT）。只能依据这些记录回答，**不得编造记录里没有的时间、"
        "地点或人物**。回答要求：①先给结论一句话；②再用 1–4 条要点展开；③每条都要带引用"
        "的场景 id 与时间区间（格式 `[scn_xxx 0:12:03–0:12:41]`）；④如果记录不足以回答，"
        "明确写「索引里没有这条」并说明缺什么。\n\n"
        f"影片：{title}（{hms(duration_s)}）\n用户指令：{question}\n\n记录：\n"
        f"{context_block(picked)}")


def parse_citations(answer: str, records: list[dict]) -> list[dict]:
    """从回答里解析引用；只保留确实出现在上下文记录里的场景。

    返回 `[{scene_id, t_start, t_end}]`（秒，与平台其它时间字段一致）。
    """
    by_id = {str(scene.get("scene_id")): scene for scene in records}
    citations: list[dict] = []
    seen: set[str] = set()
    for match in _CITATION_RE.finditer(str(answer or "")):
        scene_id = match.group(1)
        scene = by_id.get(scene_id)
        if scene is None or scene_id in seen:
            continue
        start = parse_hms(match.group(2))
        end = parse_hms(match.group(3)) if match.group(3) else None
        if start is None:
            continue
        if end is None:
            # 只写开始时刻：区间取该场景的真实结束时间（锚点仍是"这一场"）
            end = float(scene.get("t_end") or start)
        if end < start:
            continue
        seen.add(scene_id)
        citations.append({"scene_id": scene_id,
                          "t_start": round(start, 3), "t_end": round(end, 3)})
    return citations


def degraded_payload(code: str, *, lang: str = "zh", detail: str = "",
                     error_zh: str = "", error_en: str = "") -> dict:
    """结构化降级：`ok:false` + 空答案 + 空引用（**绝不编答案**）。"""
    if error_zh or error_en:
        message = error_en if lang == "en" else error_zh
    else:
        message = detail
    return {
        "ok": False,
        "answer": "",
        "citations": [],
        "evidence": [],
        "model": "",
        "input_tokens": 0,
        "output_tokens": 0,
        "context_scenes": 0,
        "degraded": code,
        "error": message,
        "error_zh": error_zh or message,
        "error_en": error_en or message,
    }
