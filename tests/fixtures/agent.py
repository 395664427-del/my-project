"""011 测试夹具：确定性 Observation/Claim/Event，不调用模型、不读真实凭证。"""

from __future__ import annotations

from typing import Any

from panoptes.capabilities.registry import ModelSnapshot
from panoptes.evidence.models import (
    Citation,
    Claim,
    ClaimMethod,
    ClaimReview,
    ClaimSubject,
    Confidence,
    LocalizedText,
    Method,
    Observation,
    ObservationContent,
    Source,
    TimeRange,
)
from panoptes.models.event import Event


def localized(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def observation(*, obs_id: str = "obs_aaaaaaaaaaaaaaaa", tenant_id: str = "t1",
                user_id: str = "u1", capability_id: str = "vlm.gateway.frame_qa",
                source_type: str = "frame", source_id: str = "v1:1.0",
                start_s: float = 1.0, end_s: float = 2.0,
                score: float = 0.8, frame_path: str = "frames/a.jpg",
                modality: str = "visual", zh: str = "画面左上有一辆白色 MPV",
                en: str = "A white MPV is at the upper left") -> Observation:
    return Observation(
        observation_id=obs_id,
        tenant_id=tenant_id,
        user_id=user_id,
        source=Source(type=source_type, id=source_id),  # type: ignore[arg-type]
        time=TimeRange(start_s=start_s, end_s=end_s),
        modality=modality,  # type: ignore[arg-type]
        content=ObservationContent(summary=localized(zh, en), label="test"),
        method=Method(capability_id=capability_id, version="1.0.0"),
        confidence=Confidence(score=score, calibrated=False, source="model"),
        evidence_ref={"frame_path": frame_path},  # type: ignore[arg-type]
    )


def claim(*, claim_id: str = "claim_aaaaaaaaaaaaaaaa", tenant_id: str = "t1",
          user_id: str = "u1", state: str = "suspected",
          evidence_ids: list[str] | None = None,
          high_risk: bool = False, citations: list[Citation] | None = None) -> Claim:
    evidence_ids = evidence_ids or ["obs_aaaaaaaaaaaaaaaa"]
    return Claim(
        claim_id=claim_id,
        tenant_id=tenant_id,
        user_id=user_id,
        statement=localized("检测到碰撞", "Collision detected"),
        subject=ClaimSubject(type="event", id="ev1"),
        predicate="contact",
        value={"type": "collision"},
        state=state,  # type: ignore[arg-type]
        confidence=Confidence(score=0.8, calibrated=False, source="fusion"),
        evidence_ids=evidence_ids,
        method=ClaimMethod(fusion="test@1", version="1.0.0"),
        review=ClaimReview(required=False),
        citations=citations or [],
    )


def event(*, state: str = "confirmed", severity: str = "high") -> Event:
    return Event.model_validate({
        "schema_version": "3.0",
        "event_id": "ev1",
        "video_id": "v1",
        "type": "collision",
        "severity": severity,
        "label": "event",
        "t_start": 1.0,
        "t_end": 2.0,
        "confidence": 0.8,
        "state": state,
        "name_zh": "碰撞",
        "name_en": "Collision",
        "guidance_zh": "建议人工复核",
        "guidance_en": "Recommend human review",
        "evidence": {
            "frames": ["frames/f1.jpg", "frames/f2.jpg"],
            "measurement": {
                "method": "gap_scan",
                "verdict": "collision",
                "confidence": 0.8,
                "impact_detected": True,
                "gap_px_min": 0.0,
            },
            "model_quotes": ["两车发生接触"],
        },
    })


def model_snapshot(**overrides: Any) -> ModelSnapshot:
    values = {
        "configured": False,
        "vision": False,
        "vision_ok": False,
        "fast_model": "",
        "strong_model": "",
        "source": "none",
        "base_url": "",
    }
    values.update(overrides)
    return ModelSnapshot(**values)
