"""045 T017: Open Re-ID embedding extraction and appearance candidate matching (`reid_extract`, `reid_compare`).

Produces schema-valid `AppearanceReIDResult` (`specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json`)
and projects `Observation(observation_type="tracking")` + `Relation(relation_type="appearance_candidate")`.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from panoptes.evidence.graph import (
    EntityEndpoint,
    LocalizedText,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    Reason,
    Relation,
    ROI,
    TimeOrder,
    Window,
)
from panoptes.providers.open_reid import OpenReIDProvider, cosine_similarity


def reid_extract(
    crops: Sequence[Any],
    *,
    track_id: str,
    source_id: str,
    window: Mapping[str, float] | Sequence[float] | None = None,
    provider: OpenReIDProvider | None = None,
) -> dict[str, Any]:
    """Extract an L2-normalized Re-ID embedding for one tracklet."""
    active_provider = provider or OpenReIDProvider()
    vec = active_provider.extract({"crops": list(crops), "track_id": track_id, "source_id": source_id})
    if vec is None:
        gap = {
            "code": "reid_provider_unavailable",
            "zh": "开放外观重识别（Re-ID）Provider 不可用；严禁把多窗口检测当唯一实体。",
            "en": "Open Re-ID appearance provider is unavailable; cross-window detections are not unique entities.",
        }
        return {
            "available": False,
            "status": "capability_gap",
            "error": gap["code"],
            "reason_code": gap["code"],
            "capability_gap": gap,
            "track_id": str(track_id or ""),
            "source_id": str(source_id or ""),
            "embedding": None,
            "candidate_only": True,
            "identity_claim": False,
            "identity_claim_prohibited": True,
        }
    return {
        "available": True,
        "status": "ok",
        "track_id": str(track_id or ""),
        "source_id": str(source_id or ""),
        "window": dict(window) if isinstance(window, Mapping) else list(window or [0.0, 1.0]),
        "embedding": vec,
        "feature_space": active_provider.feature_space.to_dict() if active_provider.feature_space else None,
        "candidate_only": True,
        "identity_claim": False,
        "identity_claim_prohibited": True,
    }


def reid_compare(
    left_embedding: Sequence[float] | None,
    right_embedding: Sequence[float] | None,
    *,
    subject_track_id: str,
    object_track_id: str,
    subject_source_id: str,
    object_source_id: str,
    subject_window: Mapping[str, float] | None = None,
    object_window: Mapping[str, float] | None = None,
    min_similarity_threshold: float = 0.60,
    disambiguation_margin: float = 0.05,
    artifact_meta: Any = None,
    left_artifact_meta: Any = None,
    right_artifact_meta: Any = None,
    provider: OpenReIDProvider | None = None,
) -> dict[str, Any]:
    """Compare two tracklet appearance embeddings and emit a schema-valid `AppearanceReIDResult`."""
    from .geometry_tool import reject_enhanced_aid_input

    for meta_obj in (artifact_meta, left_artifact_meta, right_artifact_meta):
        rejected = reject_enhanced_aid_input(meta_obj)
        if rejected is not None:
            return {
                "capability_id": "reid_compare",
                "candidate_only": True,
                "identity_claim": False,
                "status": "rejected",
                "available": False,
                "error": "enhanced_aid_measurement_rejected",
                "reason_code": "enhanced_aid_measurement_rejected",
                "capability_gap": {
                    "code": "enhanced_aid_measurement_rejected",
                    "zh": rejected["hint_zh"],
                    "en": rejected["hint_en"],
                },
                "pairs": [],
                "skipped_items": [],
                "subject_track_id": str(subject_track_id),
                "object_track_id": str(object_track_id),
                "cosine_similarity": None,
                "relation_type": "appearance_candidate",
                "identity_claim_prohibited": True,
            }
    active_provider = provider or OpenReIDProvider()
    vec_a = list(left_embedding) if left_embedding is not None else active_provider.extract({"track_id": subject_track_id})
    vec_b = list(right_embedding) if right_embedding is not None else active_provider.extract({"track_id": object_track_id})

    if vec_a is None or vec_b is None:
        gap = {
            "code": "reid_provider_unavailable",
            "zh": "开放外观重识别（Re-ID）Provider 不可用；严禁把多窗口检测当唯一实体。",
            "en": "Open Re-ID appearance provider is unavailable; cross-window detections are not unique entities.",
        }
        return {
            "capability_id": "reid_compare",
            "candidate_only": True,
            "identity_claim": False,
            "feature_space": active_provider.feature_space.to_dict() if active_provider.feature_space else None,
            "min_similarity_threshold": float(min_similarity_threshold),
            "disambiguation_margin": float(disambiguation_margin),
            "status": "capability_gap",
            "capability_gap": gap,
            "pairs": [],
            "skipped_items": [],
            "available": False,
            "error": gap["code"],
            "reason_code": gap["code"],
            "subject_track_id": str(subject_track_id),
            "object_track_id": str(object_track_id),
            "cosine_similarity": None,
            "relation_type": "appearance_candidate",
            "identity_claim_prohibited": True,
        }

    sim = cosine_similarity(vec_a, vec_b)
    sw_t = float((subject_window or {}).get("t_start", 0.0))
    ow_t = float((object_window or {}).get("t_start", 0.0))
    same_source = str(subject_source_id) == str(object_source_id)
    overlap = False
    if same_source and subject_window and object_window:
        s0, s1 = float(subject_window.get("t_start", 0.0)), float(subject_window.get("t_end", 0.0))
        o0, o1 = float(object_window.get("t_start", 0.0)), float(object_window.get("t_end", 0.0))
        overlap = max(s0, o0) < min(s1, o1)

    cand_state = "candidate" if (sim >= min_similarity_threshold and not overlap) else "rejected"
    fspace = (
        active_provider.feature_space.to_dict()
        if active_provider.feature_space is not None
        else {"model_id": "omni_v1", "feature_space_version": "1.0", "embedding_dim": len(vec_a)}
    )
    pair = {
        "pair_id": f"reidp_{subject_track_id}_{object_track_id}",
        "probe": {"source_id": str(subject_source_id), "tracklet_id": str(subject_track_id), "t_s": sw_t},
        "gallery": {"source_id": str(object_source_id), "tracklet_id": str(object_track_id), "t_s": ow_t},
        "cosine_similarity": sim,
        "temporal_reachability": {"verdict": "impossible" if overlap else "possible"},
        "candidate_state": cand_state,
        "competing_pair_ids": [],
    }
    return {
        "capability_id": "reid_compare",
        "candidate_only": True,
        "identity_claim": False,
        "feature_space": fspace,
        "min_similarity_threshold": float(min_similarity_threshold),
        "disambiguation_margin": float(disambiguation_margin),
        "status": "ok",
        "capability_gap": None,
        "pairs": [pair],
        "skipped_items": [],
        "available": True,
        "subject_track_id": str(subject_track_id),
        "object_track_id": str(object_track_id),
        "cosine_similarity": sim,
        "spatio_temporal_compatible": not overlap,
        "relation_type": "appearance_candidate",
        "identity_claim_prohibited": True,
    }


def project_reid_evidence(
    result: Mapping[str, Any],
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    t_start: float = 0.0,
    t_end: float = 1.0,
    timebase_id: str = "tb_legacy_video",
    timebase_version: str = "legacy",
    observation_id: str = "",
    relation_id: str = "",
    tool_invocation_id: str = "",
) -> tuple[Observation, Relation | None]:
    """Project an AppearanceReIDResult into an Observation and an `appearance_candidate` Relation."""
    obs_id = observation_id or f"obs_reid_{uuid.uuid4().hex[:16]}"
    rel_id = relation_id or f"rel_reid_{uuid.uuid4().hex[:16]}"
    call_id = tool_invocation_id or f"call_reid_{uuid.uuid4().hex[:16]}"
    win_end = max(float(t_end), float(t_start) + 0.25)
    win = Window(
        t_start=max(0.0, float(t_start)),
        t_end=win_end,
        timebase_id=timebase_id,
        timebase_version=timebase_version,
    )
    succeeded = bool(result.get("available"))
    gap_code = str((result.get("capability_gap") or {}).get("code") or "reid_provider_unavailable")
    subj_tid = str(result.get("subject_track_id") or "")
    obj_tid = str(result.get("object_track_id") or "")
    sim = result.get("cosine_similarity")
    fspace = result.get("feature_space") or {}
    method = MethodRef(
        capability_id="reid_compare",
        capability_version="1.0.0",
        provider_id=str(fspace.get("model_id") or "panoptes.open_reid"),
        provider_version=str(fspace.get("feature_space_version") or "1.0.0"),
        parameters_hash="sha256:" + hashlib.sha256(f"{subj_tid}:{obj_tid}".encode("utf-8")).hexdigest(),
    )
    now = datetime.now(UTC)
    obs = Observation(
        observation_id=obs_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_invocation_id=call_id,
        source_id=source_id,
        timebase_id=timebase_id,
        window=win,
        timestamps=[ObservedInstant(t=win.t_start, frame_no=0, observation_id=obs_id, source_frame=None)],
        roi=ROI(
            kind="full_frame",
            coordinate_space="not_applicable",
            target_tracklet_ids=[t for t in (subj_tid, obj_tid) if t],
        ),
        modality="visual",
        observation_type="tracking",
        method=method,
        payload=ObservationPayload(
            summary=Reason(
                code="reid_appearance_candidate" if succeeded else gap_code,
                text=LocalizedText(
                    zh=(
                        f"轨迹 {subj_tid} 与 {obj_tid} 外观余弦相似度 {sim}（仅作候选，严禁判为同一人）"
                        if succeeded
                        else f"外观重识别不可用（{gap_code}）"
                    ),
                    en=(
                        f"Tracklets {subj_tid} and {obj_tid} appearance cosine similarity {sim} (candidate only, identity confirmation prohibited)"
                        if succeeded
                        else f"Appearance Re-ID unavailable ({gap_code})"
                    ),
                ),
            ),
            quotes=[],
            fields={
                "tool": "reid_compare",
                "relation_type": "appearance_candidate",
                "candidate_only": True,
                "identity_claim": False,
                "identity_claim_prohibited": True,
                "cosine_similarity": sim,
                "pairs": list(result.get("pairs") or ()),
                "capability_gap": result.get("capability_gap"),
            },
        ),
        raw_artifact_refs=[],
        content_hash=hashlib.sha256(f"reid:{source_id}:{subj_tid}:{obj_tid}:{sim}".encode("utf-8")).hexdigest(),
        validity=ObservationValidity(
            state="valid" if succeeded else "invalid",
            reason_code=None if succeeded else gap_code,
        ),
        semantic_status="not_applicable",
        created_at=now,
    )
    relation: Relation | None = None
    if succeeded and subj_tid and obj_tid and subj_tid != obj_tid:
        relation = Relation(
            relation_id=rel_id,
            relation_type="appearance_candidate",
            subject=EntityEndpoint(entity_id=f"ent_cand_{subj_tid}", tracklet_id=subj_tid),
            object=EntityEndpoint(entity_id=f"ent_cand_{obj_tid}", tracklet_id=obj_tid),
            predicate="appearance_similarity_candidate",
            window=win,
            time_order=TimeOrder(
                subject_window=win,
                object_window=win,
                order="overlap",
                tolerance_s=0.5,
                evidence_ids=[obs_id],
            ),
            evidence_ids=[obs_id],
            mechanism_evidence_ids=[],
            alternative_explanations=[],
            alternative_search=None,
            validity="valid",
            method=method,
            revision=1,
            as_of=now,
            supersedes=[],
        )
    return obs, relation


__all__ = ["project_reid_evidence", "reid_compare", "reid_extract"]
