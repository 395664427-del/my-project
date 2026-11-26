"""top-K 候选的 ROI 语义裁决（spec 008 US5 / FR-023~027）。

三条纪律：

1. **只对 top-K**：默认 5 个候选，按 confirmed/suspected/confidence 排序；
2. **ROI 从原生像素裁**：接触前/接触时/接触后三张 + 整帧上下文，单张宽 ≤640px；
3. **不覆盖测量**：裁决结果只补充模型原话/实体/冲突；事件状态与类型仍由本地测量收口。
   解析失败、超时、低置信度都写 limitation，不写成“无事故”。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..models.event import Event
from ..models.evidence import Entity, MeasurementValidity, MeasurementVerdict
from . import p4_measure
from .p5_annotate import readable_quote


@dataclass
class AdjudicationResult:
    event_id: str
    verdict: str = ""
    event_type: str = ""
    confidence: float = 0.0
    agrees: bool | None = None
    conflict_note: str = ""
    dynamics: str = ""
    reason: str = ""
    model: str = ""
    prompt_version: str = ""
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    crops: list[str] = field(default_factory=list)
    error: str = ""

    def payload(self) -> dict:
        return {
            "event_id": self.event_id,
            "verdict": self.verdict,
            "event_type": self.event_type,
            "confidence": self.confidence,
            "agrees": self.agrees,
            "conflict_note": self.conflict_note,
            "dynamics": self.dynamics,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "latency_s": round(self.latency_s, 3),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "crops": self.crops,
            "error": self.error,
        }


def run(
    video_path: str,
    out_dir: str | Path,
    events: list[Event],
    measure: p4_measure.MeasureResult,
    *,
    cfg,
    pack,
    registry,
    client,
    ledger=None,
    profile=None,
) -> list[AdjudicationResult]:
    mode = str(getattr(cfg, "roi_adjudication", "auto") or "auto")
    spec = getattr(pack, "perception", None)
    if mode == "off" or (spec is not None and not getattr(spec, "roi_adjudication", True)):
        return []
    if client is None:
        return []
    run = getattr(measure, "perception", None)
    if run is None or not getattr(run, "outcomes", None):
        return []
    top_k = int(getattr(cfg, "roi_top_k", 0) or getattr(spec, "roi_top_k", 5) or 5)
    ranked = sorted(
        events,
        key=lambda e: (
            0 if e.state.value == "confirmed" else 1,
            -(e.confidence or 0.0),
        ),
    )[:top_k]
    out: list[AdjudicationResult] = []
    for event in ranked:
        outcome = _outcome_for(event, run)
        if outcome is None or not outcome.tracks:
            out.append(
                AdjudicationResult(
                    event_id=event.event_id,
                    error="无对应感知轨迹，跳过 ROI 裁决",
                )
            )
            continue
        result = _adjudicate_one(
            video_path, out_dir, event, outcome, cfg=cfg, pack=pack,
            registry=registry, client=client, ledger=ledger, profile=profile,
        )
        out.append(result)
        _apply_to_event(event, result)
    return out


def _outcome_for(event: Event, run):
    best = None
    best_overlap = 0.0
    for outcome in run.outcomes:
        cand = outcome.candidate
        overlap = min(float(cand.t_end), event.t_end) - max(
            float(cand.t_start), event.t_start
        )
        if overlap > best_overlap:
            best, best_overlap = outcome, overlap
    return best


def _adjudicate_one(
    video_path, out_dir, event, outcome, *, cfg, pack, registry, client, ledger, profile
) -> AdjudicationResult:
    from ..perception import roi

    t_contact = event.t_contact_est
    if t_contact is None:
        t_contact = (event.t_start + event.t_end) / 2.0
    boxes = []
    for trk in outcome.tracks[:2]:
        frame = min(trk.frames, key=lambda f: abs(f.t_s - t_contact))
        boxes.append(frame.bbox)
    duration = profile.duration_s if profile is not None else event.t_end
    width = profile.width if profile is not None else 0
    height = profile.height if profile is not None else 0
    crops = roi.extract_roi_crops(
        video_path, out_dir,
        t_contact=t_contact, boxes_at_contact=boxes,
        duration_s=duration, frame_w=width, frame_h=height,
    )
    if not crops:
        return AdjudicationResult(event_id=event.event_id, error="ROI 裁片提取失败")
    context = roi.context_frame(video_path, out_dir, t_s=t_contact, width=640)
    images = [roi.image_b64(c.path) for c in crops]
    if context:
        images.append(roi.image_b64(context))
    images = [b for b in images if b]
    if not images:
        return AdjudicationResult(event_id=event.event_id, error="ROI 图编码失败")

    tpl = registry.get("v-adjudicate", "1.0")
    prompt = tpl.render(
        domain_terms=pack.domain_terms("zh"),
        measurement_summary=_measurement_summary(event, outcome),
        duration=duration,
    )
    t0 = time.perf_counter()
    try:
        res = client.call_vision(
            images, prompt, model=getattr(cfg, "fast_model", "") or "fast", max_tokens=500
        )
    except Exception as exc:  # noqa: BLE001
        return AdjudicationResult(
            event_id=event.event_id,
            error=f"ROI 裁决调用失败：{type(exc).__name__}",
            prompt_version=tpl.qualified,
            crops=[c.path for c in crops],
        )
    latency = time.perf_counter() - t0
    if ledger is not None:
        ledger.record_call(getattr(res, "input_tokens", 0), getattr(res, "output_tokens", 0))
    if not getattr(res, "ok", False):
        return AdjudicationResult(
            event_id=event.event_id,
            error=getattr(res, "error", "调用失败")[:200],
            model=getattr(res, "model", ""),
            prompt_version=tpl.qualified,
            latency_s=latency,
            crops=[c.path for c in crops],
        )
    data = _parse_json(getattr(res, "text", ""))
    if data is None:
        return AdjudicationResult(
            event_id=event.event_id,
            error="ROI 裁决输出无法解析为 JSON（已回退到测量结论）",
            model=getattr(res, "model", ""),
            prompt_version=tpl.qualified,
            latency_s=latency,
            input_tokens=getattr(res, "input_tokens", 0),
            output_tokens=getattr(res, "output_tokens", 0),
            crops=[c.path for c in crops],
        )
    return AdjudicationResult(
        event_id=event.event_id,
        verdict=str(data.get("verdict") or ""),
        event_type=str(data.get("event_type") or ""),
        confidence=_float(data.get("confidence")),
        agrees=data.get("agrees_with_measurement") if isinstance(
            data.get("agrees_with_measurement"), bool
        ) else None,
        conflict_note=str(data.get("conflict_note") or ""),
        dynamics=str(data.get("dynamics") or ""),
        reason=str(data.get("dynamics") or data.get("conflict_note") or ""),
        model=getattr(res, "model", ""),
        prompt_version=tpl.qualified,
        latency_s=latency,
        input_tokens=getattr(res, "input_tokens", 0),
        output_tokens=getattr(res, "output_tokens", 0),
        crops=[c.path for c in crops],
    )


def _apply_to_event(event: Event, result: AdjudicationResult) -> None:
    if result.error:
        event.limitations.append(f"ROI 裁决未完成：{result.error}")
        return
    if result.reason:
        event.evidence.model_quotes.append(
            f"{readable_quote(result.reason)}（{result.prompt_version}, {result.model}）"
        )
    if result.dynamics:
        event.rationale = (
            (event.rationale + "；" if event.rationale else "")
            + f"ROI 裁决：{result.dynamics[:160]}"
        )
    m = event.evidence.measurement
    if m is None:
        return
    measured = m.verdict.value
    if m.validity is MeasurementValidity.INVALID:
        if result.verdict and result.verdict != "measurement_invalid":
            event.contradictions.append(
                "ROI 裁决给出了非「测量无效」的结论，但本地测量无效；"
                "以测量为准，接触与否无法判定（需人工复核）"
            )
        return
    if result.verdict == "collision" and m.verdict is not MeasurementVerdict.COLLISION:
        event.contradictions.append(
            f"ROI 裁决认为发生碰撞，但本地测量判为 `{measured}`；以测量为准并列展示"
        )
    elif result.verdict in ("near_miss", "normal") and m.verdict is MeasurementVerdict.COLLISION:
        event.contradictions.append(
            f"ROI 裁决认为未接触，但本地测量判为 `{measured}`；以测量为准并列展示"
        )
    if result.confidence and result.confidence < 0.4:
        event.limitations.append(
            f"ROI 裁决置信度 {result.confidence:.2f} 偏低——语义层结论仅供参考"
        )
    if result.agrees is False and result.conflict_note:
        event.contradictions.append(f"ROI 裁决自述与测量不一致：{result.conflict_note[:160]}")


def _measurement_summary(event: Event, outcome) -> str:
    m = event.evidence.measurement
    if m is None:
        return "（无测量）"
    cues = ", ".join(c.value for c in m.post_impact_cue) or "none"
    parts = [
        f"track_ids={m.track_ids}",
        f"method={m.method}",
        f"validity={m.validity.value}",
        f"gap_min_px={m.gap_px_min}",
        f"gap_min_m={m.metric_gap_min_m}",
        f"ttc_min_s={m.ttc_min_s}",
        f"impact={m.impact_detected}",
        f"post_impact_cue={cues}",
        f"track_coverage={m.track_coverage}",
        f"identity_distinct={m.identity_distinct}",
        f"verdict={m.verdict.value}",
        f"event_state={event.state.value}",
    ]
    if outcome.pair_features is not None:
        parts.append(f"gap_closing_ratio={outcome.pair_features.gap_closing_ratio}")
    return "；".join(parts)


def _parse_json(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("\n") + 1 :] if "\n" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _float(value) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def valid_entity(raw: dict) -> Entity | None:
    desc = str(raw.get("desc") or "").strip()
    role = str(raw.get("role") or "").strip() or "目标"
    if not desc:
        return None
    try:
        return Entity(role=role, desc=desc)
    except ValueError:
        return None
