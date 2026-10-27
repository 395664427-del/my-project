"""证据融合与 Claim 绑定（011 FR-027/079/080）。

规则：

- **测量优先**：`measurement.verdict` 是确定性收口；模型原话只作为佐证。冲突时
  并列保留，Claim 不升级为 confirmed。
- **独立证据门槛**：confirmed 至少两个独立 Observation（不同帧/不同能力/测量+口供）；
  不足则 suspected，并在 limitations 写缺口。
- **高风险复核**：severity=high 的 confirmed Claim 必须 `review.required=True`。
"""

from __future__ import annotations

from typing import Any

from ..models.event import Event
from .models import (
    Citation,
    Claim,
    ClaimReview,
    ClaimSubject,
    Confidence,
    LocalizedText,
    Observation,
)
from .store import independent_evidence_count

MEASUREMENT_DECISIVE = {"collision", "near_miss"}
MEASUREMENT_NEGATIVE = {"normal", "invalid"}


def _localized(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh or en or "—", en=en or zh or "—")


def _obs_of(observations: list[Observation], capability: str) -> list[Observation]:
    return [o for o in observations if o.method.capability_id == capability]


def measurement_conflict(event: Event, observations: list[Observation]) -> str:
    """返回冲突描述（空串 = 无冲突）。"""
    measurement = getattr(getattr(event, "evidence", None), "measurement", None)
    if measurement is None:
        return ""
    raw_verdict = getattr(measurement, "verdict", "") or ""
    verdict = str(getattr(raw_verdict, "value", raw_verdict))
    quotes = _obs_of(observations, "vlm.gateway.frame_qa") or [
        o for o in observations if o.modality == "text"
    ]
    if verdict in MEASUREMENT_NEGATIVE and quotes:
        return "measurement_negative_model_positive"
    if verdict in MEASUREMENT_DECISIVE and not quotes:
        return "measurement_positive_model_silent"
    return ""


def build_event_claim(event: Event, observations: list[Observation], *,
                      claim_id: str, tenant_id: str, user_id: str,
                      pack_id: str = "", min_evidence: int = 2,
                      allow_single_evidence: bool = False,
                      single_evidence_reason: str = "") -> tuple[Claim, list[str]]:
    """把 Event 与 Observation 绑成 Claim；返回 `(claim, limitations)`。"""
    limitations: list[str] = []
    ev = event
    state = "confirmed" if str(getattr(ev.state, "value", ev.state)) == "confirmed" else "suspected"
    independent = independent_evidence_count([o.model_dump(mode="json", exclude_none=True)
                                             for o in observations])
    if state == "confirmed" and independent < min_evidence and not allow_single_evidence:
        limitations.append(
            f"仅 {independent} 个独立证据，低于 confirmed 门槛 {min_evidence}；保持疑似。")
        state = "suspected"
    conflict = measurement_conflict(ev, observations)
    if conflict == "measurement_negative_model_positive":
        limitations.append("测量结论与模型口供冲突；以测量为准，结论保持疑似并并列呈现。")
        state = "suspected"
    elif conflict == "measurement_positive_model_silent":
        limitations.append("测量给出倾向结论但模型未提供原话；仅凭测量不升级为已确认。")
        state = "suspected"
    if state == "confirmed" and allow_single_evidence and single_evidence_reason:
        limitations.append("单证据例外：" + single_evidence_reason)

    evidence_ids = [o.observation_id for o in observations]
    citations = []
    for index, obs in enumerate(observations, 1):
        frame = obs.evidence_ref.frame_path if obs.evidence_ref else ""
        citations.append(Citation(
            citation_id=f"cit_{index}",
            observation_id=obs.observation_id,
            locator={"time": obs.time.start_s, "frame_path": frame},
            label=_localized(f"证据 {index}", f"Evidence {index}"),
            accessible=True,
        ))
    high_risk = str(getattr(ev.severity, "value", ev.severity)) == "high"
    review = ClaimReview(required=bool(high_risk and state == "confirmed"))
    statement = _localized(
        ev.name_zh or f"检测到 {ev.type.value} 事件",
        ev.name_en or f"Detected event: {ev.type.value}",
    )
    claim = Claim(
        claim_id=claim_id,
        tenant_id=tenant_id,
        user_id=user_id,
        statement=statement,
        subject=ClaimSubject(type="event", id=ev.event_id),
        predicate=str(getattr(ev.type, "value", ev.type)),
        value={
            "type": str(getattr(ev.type, "value", ev.type)),
            "severity": str(getattr(ev.severity, "value", ev.severity)),
            "t_start": ev.t_start, "t_end": ev.t_end,
            "measurement_verdict": str(getattr(
                getattr(getattr(ev.evidence, "measurement", None), "verdict", ""), "value",
                getattr(getattr(ev.evidence, "measurement", None), "verdict", "")) or ""),
        },
        state=state,  # type: ignore[arg-type]
        confidence=Confidence(
            score=float(ev.confidence or 0.0), calibrated=False,
            source="measurement" if ev.evidence.measurement else "fusion"),
        evidence_ids=evidence_ids,
        method={"fusion": "measurement_first@1", "version": "1.0.0"},  # type: ignore[arg-type]
        review=review,
        citations=citations,
    )
    # 发布门槛：confirmed 需要至少两个证据 + 引用；高风险需要 review.required。
    claim.validate_publishable(
        min_evidence=min_evidence,
        allow_single_evidence=allow_single_evidence,
        single_evidence_reason=single_evidence_reason,
        high_risk=high_risk,
    )
    limitations.extend(list(ev.limitations or []))
    return claim, limitations


def fuse_claim(*, claim_id: str, tenant_id: str, user_id: str,
               statement: LocalizedText, predicate: str, value: Any,
               support: list[Observation], counter: list[Observation] | None = None,
               min_evidence: int = 2, high_risk: bool = False,
               allow_single_evidence: bool = False,
               single_evidence_reason: str = "") -> tuple[Claim, list[str]]:
    """通用融合：support/counter 分开；confirmed 需独立证据门槛。"""
    counter = counter or []
    limitations: list[str] = []
    state = "suspected"
    independent = independent_evidence_count(
        [o.model_dump(mode="json", exclude_none=True) for o in support])
    if independent >= min_evidence or allow_single_evidence:
        state = "confirmed"
    else:
        limitations.append(
            f"独立证据 {independent} 个，低于 confirmed 门槛 {min_evidence}。")
    if counter:
        state = "suspected"
        limitations.append(f"存在 {len(counter)} 个反证；不升级为已确认。")
    citations = []
    for index, obs in enumerate(support + counter, 1):
        citations.append(Citation(
            citation_id=f"cit_{index}", observation_id=obs.observation_id,
            locator={"time": obs.time.start_s}, accessible=True,
        ))
    claim = Claim(
        claim_id=claim_id, tenant_id=tenant_id, user_id=user_id,
        statement=statement, subject=ClaimSubject(type="video", id=str(value.get("video_id") if isinstance(value, dict) else "video")),
        predicate=predicate, value=value,
        state=state,  # type: ignore[arg-type]
        confidence=Confidence(
            score=max([o.confidence.score for o in support] or [0.0]),
            calibrated=False, source="fusion"),
        evidence_ids=[o.observation_id for o in support],
        counter_evidence_ids=[o.observation_id for o in counter],
        method={"fusion": "evidence_fusion@1", "version": "1.0.0"},  # type: ignore[arg-type]
        review=ClaimReview(required=bool(high_risk and state == "confirmed")),
        citations=citations,
    )
    claim.validate_publishable(
        min_evidence=min_evidence, allow_single_evidence=allow_single_evidence,
        single_evidence_reason=single_evidence_reason, high_risk=high_risk)
    return claim, limitations
