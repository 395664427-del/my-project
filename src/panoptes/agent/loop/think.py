"""视觉判读（032 · US2 前置）：把"采到的帧"变成"看到的描述"。

**这是唯一允许产出语义的地方**，因此提示词按勘察结论里最贵的一条写死：

- 只描述**这一个窗口**里看得见的内容，禁止推断窗口外（否则单窗口会被说成全片结论）；
- 看不清就写"看不清"，**不要补全**；
- 如果问的东西在画面里**不存在**，必须明确说"没有相关证据"——这正是陷阱题
  （"有没有警察开枪"）唯一可接受的行为；
- 输出必须是**事实陈述**，不写建议、不写处置、不下责任结论（产品红线）。

失败一律返回 `ok=False` 并带原因，由端口层转成 `coverage.failed`，绝不静默。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Sequence

#: 一次判读最多带多少帧。>16 帧对 VLM 的边际收益很低，成本却线性涨。
MAX_FRAMES = 16


@dataclass
class Reading:
    ok: bool = False
    text: str = ""
    text_zh: str = ""
    text_en: str = ""
    error: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


def _split_bilingual(text: str) -> tuple[str, str]:
    """把"中文 --- 英文"拆开；拆不出就只用原文，并让上层知道英文缺失。"""
    raw = str(text or "").strip()
    for sep in ("\n---\n", "\n---", "---\n", "\n\n---\n\n"):
        if sep in raw:
            left, _, right = raw.partition(sep)
            return left.strip(), right.strip()
    return raw, ""


def _prompt(*, question: str, span: dict[str, float], n_frames: int, lang: str) -> str:
    zh = lang != "en"
    head = (
        f"你在看一段视频里的 {n_frames} 帧，时间范围 {span['t_start']:.1f}–{span['t_end']:.1f}s。"
        if zh else
        f"You are looking at {n_frames} frames from {span['t_start']:.1f}-{span['t_end']:.1f}s."
    )
    rules = (
        "\n规则（必须遵守）："
        "\n1) 只描述这些帧里**看得见**的内容；看不清就写“看不清”，不要根据常识补全。"
        "\n2) 不要推断这几帧之外发生了什么，也不要把它们说成整段视频的结论。"
        "\n3) 如果问题问的对象或事件在画面里**不存在**，直接回答“没有相关证据”，不要编造。"
        "\n4) 只给事实陈述，不给建议、不判定责任、不猜身份。"
        if zh else
        "\nRules (mandatory):"
        "\n1) Describe only what is visible in these frames; say \"cannot tell\" instead of filling gaps."
        "\n2) Never infer outside these frames or present them as a whole-video conclusion."
        "\n3) If the asked object/event is NOT present, answer \"no related evidence\" — do not invent."
        "\n4) Facts only: no advice, no liability, no identity guesses."
    )
    ask = f"\n问题：{question}" if zh else f"\nQuestion: {question}"
    tail = (
        "\n输出格式（严格）：先写 3–6 句中文，然后单独一行 `---`，再写对应的英文。"
        if zh else
        "\nOutput format (strict): 3-6 sentences in Chinese, then a line with `---`, "
        "then the same in English."
    )
    return head + rules + ask + tail


class VisionDescriber:
    """把 `LLMClient.call_vision` 包成端口层能直接用的判读器。"""

    def __init__(self, client: Any, model: str, *, lang: str = "zh",
                 timeout_s: float = 90.0, max_tokens: int = 600) -> None:
        self.client = client
        self.model = str(model or "")
        self.lang = "en" if str(lang).lower().startswith("en") else "zh"
        self.timeout_s = float(timeout_s)
        self.max_tokens = int(max_tokens)

    @property
    def available(self) -> bool:
        return bool(self.client and self.model)

    def describe(self, frames: Sequence[str], *, question: str,
                 span: dict[str, float]) -> Reading:
        if not self.available:
            return Reading(ok=False, error="no_vision_model", model=self.model)
        picked = list(frames)[:MAX_FRAMES]
        if not picked:
            return Reading(ok=False, error="no_frames", model=self.model)
        prompt = _prompt(question=question, span=span, n_frames=len(picked), lang=self.lang)
        started = time.time()
        try:
            result = self.client.call_vision(picked, prompt, model=self.model,
                                             max_tokens=self.max_tokens,
                                             timeout=self.timeout_s)
        except Exception as exc:  # noqa: BLE001 - 判读失败要能被端口层记账
            return Reading(ok=False, error=f"{type(exc).__name__}", model=self.model)
        text = str(getattr(result, "text", "") or "").strip()
        if not getattr(result, "ok", False) or not text:
            return Reading(ok=False,
                           error=str(getattr(result, "error", "") or "empty_response"),
                           input_tokens=int(getattr(result, "input_tokens", 0) or 0),
                           output_tokens=int(getattr(result, "output_tokens", 0) or 0),
                           model=self.model)
        zh_text, en_text = _split_bilingual(text)
        elapsed = time.time() - started
        return Reading(ok=True, text=zh_text, text_zh=zh_text, text_en=en_text,
                       input_tokens=int(getattr(result, "input_tokens", 0) or 0),
                       output_tokens=int(getattr(result, "output_tokens", 0) or 0),
                       model=self.model) if elapsed >= 0 else Reading(ok=True, text=text)


SYNTH_RULES = (
    "你是勘查员的收尾环节。下面列出你**实际看过**的窗口与观察（带时间）。"
    "请围绕用户问题给出结论，格式固定：\n"
    "1) 结论：有 / 没有 / 疑似（三选一，不许含糊）\n"
    "2) 依据：每个判断后面跟时间点，只能引用下面列出的观察\n"
    "3) 看不清：还缺哪些信息或哪些时段没看\n"
    "硬规则：不得引入下面没有的内容；不得猜身份、不得判责任；看不清就写看不清。"
    "\n然后单独一行 `---`，再写英文版。"
)


def synthesize(client: Any, model: str, *, question: str, digest: str,
               lang: str = "zh", timeout_s: float = 60.0,
               max_tokens: int = 800) -> Reading:
    """把散落的观察收敛成一条结论。失败返回 ok=False，由调用方退回拼接文本。"""
    if not client or not model:
        return Reading(ok=False, error="no_model", model=model)
    prompt = (f"用户问题：{question}\n\n你看过的观察：\n{digest}\n\n"
              f"{SYNTH_RULES}")
    messages = [{"role": "system", "content": "你只根据给定观察作答，不臆测。"},
                {"role": "user", "content": prompt}]
    try:
        result = client.call_text(messages, model=model, max_tokens=max_tokens,
                                  timeout=timeout_s, temperature=0.2)
    except Exception as exc:  # noqa: BLE001
        return Reading(ok=False, error=type(exc).__name__, model=model)
    text = str(getattr(result, "text", "") or "").strip()
    if not getattr(result, "ok", False) or not text:
        return Reading(ok=False, error="empty_response", model=model)
    zh_text, en_text = _split_bilingual(text)
    return Reading(ok=True, text=zh_text, text_zh=zh_text, text_en=en_text,
                   input_tokens=int(getattr(result, "input_tokens", 0) or 0),
                   output_tokens=int(getattr(result, "output_tokens", 0) or 0),
                   model=model)


__all__ = ["MAX_FRAMES", "Reading", "SYNTH_RULES", "VisionDescriber", "synthesize"]
