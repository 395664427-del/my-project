"""场景卡（040 T022 / FR-018–FR-023 / FR-034 / SC-006）。

这是整条链路**唯一的重型成本**：每场景 3–6 帧过一次视觉模型。

诚实规则（每一条都会落进 `card_status`，不是口号）
--------------------------------------------------
- 缺字段、非严格 JSON、被 `max_tokens` 截断 → **重试 1 次**，仍失败记 `parse_failed`，
  **绝不填默认值**（填"未知"会把解析失败伪装成成功结论）。
- 缺证据帧（抽不到图）→ `low_evidence`。
- 被降级策略跳过 → `degraded_skipped`（既不是失败也不是有卡）。
- 禁字段 `motive` / `emotion_cause` / `plot_meaning` 出现即 `parse_failed`：
  画面能支撑"两个人在门口站着"，支撑不了"他因为愧疚而站着"。
- 地点必须标 `place_inferred=1`；模型给不出就写"未知"，**不得编地址**。

提示词里必须带"你只有画面"这句（FR-033），否则模型会开始编对白。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

#: 禁字段：出现即判为越界（FR-021）。
FORBIDDEN_FIELDS = ("motive", "emotion_cause", "plot_meaning")
#: 允许的字段集合：多一个都不收，避免模型自由发挥被当成结构化数据。
ALLOWED_FIELDS = ("place", "place_zh", "place_en", "action_zh", "action_en")

_PROMPT_ZH = (
    "你只有画面，没有对白与字幕。只能描述**看得见**的东西；看不清就写「未知」。"
    "不得推断剧情因果、人物动机、情绪原因，也不得猜测人物关系。"
    "严格输出 JSON，不要解释、不要代码块："
    '{"place_zh":"地点（推断，看不清写未知）","place_en":"place (inferred)",'
    '"action_zh":"用一句话概括这些帧里发生的事","action_en":"one sentence"}'
    "多帧时不要逐帧描述，也不要写「第一张图/第二张图」。"
)
_PROMPT_EN = (
    "You only have the image: no dialogue, no subtitles. Describe only what is visible; "
    "write \"unknown\" when unsure. Do not infer plot causality, motives, or emotions. "
    "Summarise the whole clip in one sentence; do not describe frames one by one. "
    "Return strict JSON only: "
    '{"place_zh":"...","place_en":"...","action_zh":"...","action_en":"..."}'
)

_JSON_RE = re.compile(r"\{.*\}", re.S)

CARD_STATUSES = ("ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped")


@dataclass
class CardResult:
    scene_id: str
    status: str
    place_zh: str = ""
    place_en: str = ""
    action_zh: str = ""
    action_en: str = ""
    frames: int = 0
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    error: str = ""
    notes: list[str] = field(default_factory=list)

    def as_row(self) -> dict:
        return {
            "status": self.status,
            "place_zh": self.place_zh,
            "place_en": self.place_en,
            "action_zh": self.action_zh,
            "action_en": self.action_en,
        }


def build_prompt(lang: str = "zh") -> str:
    return _PROMPT_EN if str(lang).startswith("en") else _PROMPT_ZH


def parse_card(text: str) -> tuple[dict | None, str]:
    """严格解析。返回 (字段 dict, 错误码)。错误码非空即必须降级。"""
    raw = (text or "").strip()
    if not raw:
        return None, "empty"
    match = _JSON_RE.search(raw)
    if not match:
        return None, "no_json"
    try:
        data = json.loads(match.group(0))
    except (TypeError, ValueError):
        return None, "bad_json"
    if not isinstance(data, dict):
        return None, "not_object"
    banned = [key for key in FORBIDDEN_FIELDS if key in data]
    if banned:
        return None, f"forbidden:{','.join(banned)}"
    unknown = [key for key in data if key not in ALLOWED_FIELDS]
    if unknown:
        return None, f"unexpected:{','.join(sorted(unknown)[:3])}"
    out = {key: str(data.get(key) or "").strip() for key in ALLOWED_FIELDS if data.get(key)}
    if not (out.get("place_zh") or out.get("place_en")):
        return None, "missing_place"
    if not (out.get("action_zh") or out.get("action_en")):
        return None, "missing_action"
    return out, ""


def card_one(
    client: object,
    *,
    scene_id: str,
    frames: list[str],
    model: str,
    lang: str = "zh",
    max_tokens: int = 240,
    timeout_s: float = 60.0,
) -> CardResult:
    """给一个场景出卡。`frames` 是 base64 列表（按时间顺序）。"""
    if not frames:
        return CardResult(scene_id=scene_id, status="low_evidence", error="no_frames")
    prompt = build_prompt(lang)
    attempts = 0
    last_error = ""
    in_tokens = out_tokens = 0
    latency = 0.0
    for attempts in (1, 2):
        try:
            result = client.call_vision(
                list(frames), prompt, model=model, max_tokens=max_tokens, timeout=timeout_s)
        except Exception as exc:  # noqa: BLE001 - 调用异常也要记账后重试一次
            last_error = f"call_error:{type(exc).__name__}"
            continue
        latency += float(getattr(result, "latency_s", 0.0) or 0.0)
        in_tokens += int(getattr(result, "input_tokens", 0) or 0)
        out_tokens += int(getattr(result, "output_tokens", 0) or 0)
        if not getattr(result, "ok", False):
            last_error = f"model_error:{str(getattr(result, 'error', ''))[:80]}"
            continue
        if getattr(result, "truncated", False):
            last_error = "truncated"
            continue
        fields, error = parse_card(getattr(result, "text", ""))
        if fields is None:
            last_error = error
            continue
        return CardResult(
            scene_id=scene_id, status="ok",
            place_zh=fields.get("place_zh", ""), place_en=fields.get("place_en", ""),
            action_zh=fields.get("action_zh", ""), action_en=fields.get("action_en", ""),
            frames=len(frames), attempts=attempts,
            input_tokens=in_tokens, output_tokens=out_tokens,
            latency_s=round(latency, 2),
        )
    return CardResult(
        scene_id=scene_id, status="parse_failed", frames=len(frames), attempts=attempts,
        input_tokens=in_tokens, output_tokens=out_tokens, latency_s=round(latency, 2),
        error=last_error or "unknown",
    )


def frame_payload(paths: list[Any], *, encode: Any) -> list[str]:
    """把帧路径转成 base64 列表（注入 `encode` 便于测试与复用）。"""
    return [encode(path) for path in paths]


def summarize(results: list[CardResult]) -> dict:
    """卡片五类计数 + token 合计。**失败与降级分列**，不许合并成一个"失败率"。"""
    counts: dict[str, int] = {status: 0 for status in CARD_STATUSES}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return {
        "total": len(results),
        **{f"cards_{status}": counts.get(status, 0) for status in CARD_STATUSES},
        "input_tokens": sum(r.input_tokens for r in results),
        "output_tokens": sum(r.output_tokens for r in results),
        "latency_s": round(sum(r.latency_s for r in results), 2),
    }
