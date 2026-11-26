"""并行分析的提示词与词表（场景包边界，宪法 VII / FR-063）。

`agent/superpod/` 只读这些模板，不内嵌领域词。新增行业只加一个 key，不改执行面。
模板要求模型输出**可解析 JSON**；解析失败按 `parse_error` 记录，不静默重试。
"""

from __future__ import annotations

_GENERIC = {
    "window_zh": (
        "你在看一段 {duration:.1f} 秒的监控/记录影像（窗口 {t0:.1f}-{t1:.1f}s）。"
        "用户问题：{question}\n"
        "请只描述画面中能直接看到的事实，并给出时间点（秒，相对本窗口）。"
        "如果没有值得关注的内容，也请明确说“本窗口未见异常”，不要猜测。"
        "输出 JSON：{{\"summary_zh\": str, \"summary_en\": str, "
        "\"observations\": [{{\"t\": float, \"text_zh\": str, \"text_en\": str, \"score\": float}}], "
        "\"confidence\": float(0-1)}}。不要输出 JSON 以外的文字。"
    ),
    "window_en": (
        "You are watching a {duration:.1f}s surveillance/recording clip (window {t0:.1f}-{t1:.1f}s). "
        "User question: {question}\n"
        "Describe only directly visible facts with timestamps in seconds relative to this window. "
        "If nothing notable appears, say “no anomaly in this window”; do not speculate. "
        "Return JSON: {{\"summary_zh\": str, \"summary_en\": str, "
        "\"observations\": [{{\"t\": float, \"text_zh\": str, \"text_en\": str, \"score\": float}}], "
        "\"confidence\": float(0-1)}}. Output JSON only."
    ),
    "frame_zh": (
        "这是一组按时间排序的帧（{t0:.1f}-{t1:.1f}s）。子问题：{sub_question}\n"
        "只回答这个子问题；说明依据的帧序号与可见事实。"
        "输出 JSON：{{\"answer_zh\": str, \"answer_en\": str, \"confidence\": float(0-1)}}。"
    ),
    "frame_en": (
        "These are time-ordered frames ({t0:.1f}-{t1:.1f}s). Sub-question: {sub_question}\n"
        "Answer only this sub-question; cite frame indices and visible facts. "
        "Return JSON: {{\"answer_zh\": str, \"answer_en\": str, \"confidence\": float(0-1)}}."
    ),
    "tile_zh": (
        "这是卫星/航拍影像的一个 {width}×{height} 像素切片。用户问题：{question}\n"
        "只描述切片中能直接看到的事实：目标类别、数量估计、在切片内的位置（左/中/右、上/中/下），"
        "以及无法确认的部分；不要猜测看不到的东西，也不要把影像外推成全景结论。"
        "输出 JSON：{{\"summary_zh\": str, \"summary_en\": str, "
        "\"findings\": [{{\"target_zh\": str, \"target_en\": str, \"count\": int|null, "
        "\"position\": str, \"confidence\": float(0-1)}}], \"confidence\": float(0-1)}}。"
        "不要输出 JSON 以外的文字。"
    ),
    "tile_en": (
        "This is a {width}×{height} px tile from satellite/aerial imagery. User question: {question}\n"
        "Describe only directly visible facts: target class, estimated count, position within the tile "
        "(left/center/right, top/middle/bottom), and what cannot be confirmed. "
        "Do not speculate or extrapolate beyond this tile. "
        "Return JSON: {{\"summary_zh\": str, \"summary_en\": str, "
        "\"findings\": [{{\"target_zh\": str, \"target_en\": str, \"count\": int|null, "
        "\"position\": str, \"confidence\": float(0-1)}}], \"confidence\": float(0-1)}}. "
        "Output JSON only."
    ),
    # 反事实式提问（VSS freeze-test 的通用形态）：先写“什么都没发生”的预期，
    # 再只报与之不符的部分。比“有没有值得确认的变化”更能压住自由发挥。
    "sub_question": (
        "假设本窗口内什么都没发生：画面应该是什么样？先写出你会预期的三件事"
        "（背景/光照/常态人流或车流），再指出实际画面与之不符的地方；"
        "完全一致就明确回答“未见异常”。"
    ),
    "trigger": "activity_peak",
}

_TRAFFIC = {
    **_GENERIC,
    "sub_question": "画面中是否出现道路使用者的异常行为或接触？",
    "trigger": "candidate_activity",
}

PROMPTS: dict[str, dict] = {"generic": _GENERIC, "traffic": _TRAFFIC}


def prompts_for(pack_id: str) -> dict:
    """未知场景包回退到 generic，并在调用方如实标注 `pack.id=generic`。"""
    return PROMPTS.get(pack_id or "generic", _GENERIC)


def pack_version(pack_id: str) -> str:
    return "1.0.0" if (pack_id or "generic") in PROMPTS else "1.0.0"
