"""大模型复核：把小模型候选变成可写入报告的定性结论。

关键纪律：

- **允许否定**：VLM 的主要价值之一是排除小模型误报（车灯、反光、路面标线）。
  `is_hazard=false` 是正常结果，不是失败。
- **双语强制**：同一事件要进中英两份报告；缺一种语言时用候选的双语模板补齐，
  并在 `filled_from_candidate` 里如实标记。
- **失败不冒充结论**：调用失败/解析失败返回 `is_hazard=None`，由调用方把候选
  列入"已知局限"（无模型原话 → 事件不进正文），而不是写成"未发现异常"。
"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..config import RunConfig
from ..llm.calllog import log_call
from ..llm.client import LLMClient
from ..models.budget import BudgetLedger
from ..prompts.registry import PromptRegistry
from ..scenario.schema import ScenarioPack
from ..smallmodel.types import SmallModelEvent


@dataclass
class HazardReview:
    is_hazard: bool | None
    type_id: str
    t_start: float
    t_end: float
    confidence: float
    severity: str
    description_zh: str
    description_en: str
    surroundings_zh: str = ""
    surroundings_en: str = ""
    source_zh: str = ""
    source_en: str = ""
    reason_zh: str = ""
    reason_en: str = ""
    raw: str = ""
    error: str = ""
    model: str = ""
    prompt_version: str = ""
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    filled_from_candidate: list[str] = field(default_factory=list)


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _extract_json(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    if start < 0:
        raise ValueError("响应中没有 JSON 对象")
    obj, _ = json.JSONDecoder().raw_decode(raw[start:])
    if not isinstance(obj, dict):
        raise ValueError("响应 JSON 不是对象")
    return obj


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def review_candidate(
    client: LLMClient | None,
    cfg: RunConfig,
    pack: ScenarioPack,
    event: SmallModelEvent,
    registry: PromptRegistry,
    ledger: BudgetLedger,
    out_dir: Path,
    *,
    model: str,
    duration_s: float,
) -> HazardReview:
    """调用一次 VLM 复核候选；失败时返回 `is_hazard=None` 并保留错误。"""
    allowed = [e.id for e in pack.event_types]
    tpl = registry.get("v-hazard")
    summary_zh = event.description_zh
    summary_en = event.description_en
    candidate_summary = (
        f"type={event.type_id}; t={event.t_start:.2f}-{event.t_end:.2f}s; "
        f"confidence={event.confidence:.2f}; trigger={event.metric}; "
        f"metrics={json.dumps(event.metrics, ensure_ascii=False)}; "
        f"zh: {summary_zh}; en: {summary_en}"
    )
    prompt = tpl.render(
        duration=duration_s,
        domain_terms=pack.domain_terms("en"),
        concern=cfg.concern,
        candidate_summary=candidate_summary,
        allowed_types=", ".join(allowed),
    )

    images: list[Path] = []
    for ev in event.evidence[:4]:
        if ev.image:
            images.append(out_dir / ev.image)
    for ev in event.evidence[:2]:
        if ev.crop:
            images.append(out_dir / ev.crop)
    images = [p for p in images if p.is_file()][:6]
    if not images:
        return HazardReview(
            is_hazard=None, type_id=event.type_id,
            t_start=event.t_start, t_end=event.t_end,
            confidence=event.confidence,
            severity=pack.spec_of(event.type_id).severity if pack.spec_of(event.type_id) else "medium",
            description_zh=summary_zh, description_en=summary_en,
            error="没有可用的证据帧，未调用大模型",
            model=model, prompt_version=tpl.qualified,
        )
    if client is None:
        return HazardReview(
            is_hazard=None, type_id=event.type_id,
            t_start=event.t_start, t_end=event.t_end,
            confidence=event.confidence,
            severity=pack.spec_of(event.type_id).severity if pack.spec_of(event.type_id) else "medium",
            description_zh=summary_zh, description_en=summary_en,
            error="没有可用的大模型凭证，候选未复核",
            model=model, prompt_version=tpl.qualified,
        )

    t0 = time.time()
    b64s = [_b64(p) for p in images]
    res = client.call_vision(b64s, prompt, model=model, max_tokens=900)
    latency = time.time() - t0
    ledger.record_call(res.input_tokens, res.output_tokens)
    log_call(cfg.call_log_path, {
        "stage": "P2_HAZARD_REVIEW",
        "model": model,
        "prompt": tpl.name,
        "prompt_version": tpl.qualified,
        "window_start": event.t_start,
        "window_end": event.t_end,
        "fps": 0,
        "frames": len(b64s),
        "cached": False,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "latency_s": round(res.latency_s, 3),
        "ok": res.ok,
        "error": res.error,
        "parse_failed": not res.ok,
        "gateway": getattr(client, "gateway_id", ""),
    })

    spec = pack.spec_of(event.type_id)
    default_severity = spec.severity if spec else "medium"
    base = HazardReview(
        is_hazard=None, type_id=event.type_id,
        t_start=event.t_start, t_end=event.t_end,
        confidence=event.confidence,
        severity=default_severity,
        description_zh=summary_zh, description_en=summary_en,
        raw=res.text, model=model, prompt_version=tpl.qualified,
        latency_s=round(latency, 3),
        input_tokens=res.input_tokens, output_tokens=res.output_tokens,
    )
    if res.error:
        base.error = res.error
        return base
    try:
        data = _extract_json(res.text)
    except Exception as exc:  # noqa: BLE001 - 模型输出不可解析必须如实记录
        base.error = f"复核响应解析失败：{type(exc).__name__}: {exc}"
        return base

    is_hazard = data.get("is_hazard")
    if not isinstance(is_hazard, bool):
        base.error = "复核响应缺少布尔 is_hazard"
        return base
    type_id = str(data.get("type_id") or event.type_id).strip()
    if type_id not in allowed:
        type_id = event.type_id
    filled: list[str] = []
    fields = {}
    for key in (
        "description_zh", "description_en", "surroundings_zh", "surroundings_en",
        "source_zh", "source_en", "reason_zh", "reason_en",
    ):
        value = str(data.get(key) or "").strip()
        fields[key] = value
    for key, fallback in (
        ("description_zh", summary_zh),
        ("description_en", summary_en),
    ):
        if not fields[key]:
            fields[key] = fallback
            filled.append(key)
    try:
        conf = _clamp(float(data.get("confidence", event.confidence)), 0.0, 1.0)
    except (TypeError, ValueError):
        conf = event.confidence
    severity = str(data.get("severity") or default_severity)
    if severity not in ("high", "medium", "low"):
        severity = default_severity
    try:
        t_start = _clamp(float(data.get("t_start", event.t_start)), 0.0, duration_s)
        t_end = _clamp(float(data.get("t_end", event.t_end)), 0.0, duration_s)
    except (TypeError, ValueError):
        t_start, t_end = event.t_start, event.t_end
    if t_end <= t_start:
        t_start, t_end = event.t_start, event.t_end
    return HazardReview(
        is_hazard=is_hazard,
        type_id=type_id,
        t_start=round(t_start, 2),
        t_end=round(t_end, 2),
        confidence=round(conf, 3),
        severity=severity,
        description_zh=fields["description_zh"],
        description_en=fields["description_en"],
        surroundings_zh=fields["surroundings_zh"],
        surroundings_en=fields["surroundings_en"],
        source_zh=fields["source_zh"],
        source_en=fields["source_en"],
        reason_zh=fields["reason_zh"],
        reason_en=fields["reason_en"],
        raw=res.text,
        model=model,
        prompt_version=tpl.qualified,
        latency_s=round(latency, 3),
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
        filled_from_candidate=filled,
    )
