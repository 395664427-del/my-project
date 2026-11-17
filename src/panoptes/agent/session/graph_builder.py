"""T171: build one typed EvidenceGraph for a finished InvestigationSession turn.

Before this module the default production path handed the StopPolicy
``evidence_graph=None`` on every turn.  The StopPolicy could then only answer
"unknown / evidence_graph_empty" — it could never say *what* was missing, and
the required question could never be closed.

This builder is the single place that assembles the graph, so the graph can
never drift from the observations the tools actually produced.  It is
deliberately conservative:

* a claim is ``suspected`` until a reviewer really verified it — T172 wires the
  four verification layers, this module does not fake them;
* the verification record is written with ``execution_status="not_performed"``
  so the StopPolicy keeps reporting the honest reason instead of a green tick;
* a claim only becomes body-eligible when it really has evidence *and*
  citations; a turn with no evidence produces no claim at all.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from ...evidence.graph import (
    Claim,
    ClaimPolicy,
    Citation,
    CitationFrameRef,
    CitationLocator,
    EvidenceGraph,
    EvidenceRef,
    LocalizedText,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    Reason,
    ROI,
    Scope,
    Window,
)


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dict(dump(mode="json"))
    return {}


def observation_from_envelope(
    envelope: Mapping[str, Any], *, investigation_id: str, tenant_id: str, user_id: str,
) -> Observation | None:
    """Rebuild a typed Observation from its 041 envelope.

    The envelope keeps the fields the typed Observation needs (window,
    timestamps, ROI, method, summary, quotes, acquisition), so the graph can be
    built from what the trace already carries instead of a second accounting.
    Returns ``None`` when the envelope is not an observation we can honour.
    """
    evidence = _as_mapping(envelope.get("evidence"))
    observation_id = str(evidence.get("id") or "")
    if not observation_id.startswith("obs_"):
        return None
    # 041 信封里 typed_payload 本身就是字段表（observation_envelope 把
    # payload.fields 与 observation_id/window/timestamps/roi/method 合并在一起）。
    fields = _as_mapping(envelope.get("typed_payload"))
    if not fields:
        fields = _as_mapping(_as_mapping(envelope.get("typed_payload")).get("fields"))
    window_raw = _as_mapping(fields.get("window"))
    roi_raw = _as_mapping(fields.get("roi"))
    method_raw = _as_mapping(fields.get("method"))
    timestamps_raw = list(fields.get("timestamps") or [])
    if not window_raw or not timestamps_raw or not method_raw:
        return None
    try:
        window = Window.model_validate(window_raw)
        roi = ROI.model_validate(roi_raw) if roi_raw else ROI(
            kind="full_frame", coordinate_space="not_applicable")
        method = MethodRef.model_validate(method_raw)
    except Exception:  # noqa: BLE001 - 不可还原的观测一律不进入证据图
        return None
    instants = []
    for point in timestamps_raw:
        item = _as_mapping(point)
        value = item.get("t")
        if not isinstance(value, (int, float)):
            continue
        if not window.t_start <= float(value) < window.t_end:
            continue
        instants.append({
            "t": float(value),
            "frame_no": item.get("frame_no"),
            "observation_id": observation_id,
            "source_frame": item.get("source_frame"),
        })
    if not instants:
        return None
    validity_state = str(envelope.get("validity") or "unknown")
    if validity_state not in {"valid", "invalid", "unknown"}:
        validity_state = "unknown"
    # 信封里的 summary 可能是工具结果的普通文本，也可能是 typed Reason；
    # 只有后者能还原成 ObservationPayload.summary，文本一律不冒充理由码。
    summary_raw = fields.get("summary")
    summary = summary_raw if isinstance(summary_raw, Mapping) and "code" in summary_raw else None
    quotes_raw = fields.get("quotes")
    quotes = list(quotes_raw) if isinstance(quotes_raw, (list, tuple)) else []
    try:
        return Observation(
            observation_id=observation_id,
            investigation_id=investigation_id,
            tenant_id=tenant_id,
            user_id=user_id,
            observation_type=str(envelope.get("observation_type") or "tool_output"),
            tool_invocation_id=fields.get("tool_invocation_id"),
            source_id=str(envelope.get("source_id") or "unknown"),
            content_hash=str(envelope.get("content_hash") or "unknown"),
            timebase_id=str(window.timebase_id),
            window=window,
            timestamps=instants,
            roi=roi,
            modality=str(fields.get("modality") or "visual"),
            method=method,
            payload=ObservationPayload(
                summary=summary,
                quotes=quotes,
                fields={key: value for key, value in fields.items()
                        if key not in {"summary", "quotes", "acquisition"}},
                acquisition=fields.get("acquisition"),
            ),
            validity=ObservationValidity(state=validity_state),
            semantic_status=str(envelope.get("semantic_status") or "unknown"),
            created_at=datetime.now(UTC),
        )
    except Exception:  # noqa: BLE001 - 契约不满足的观测不进证据图
        return None


def _verification_record(claim_id: str, question_id: str) -> dict[str, Any]:
    """One honest verification record: the layers exist, none has been performed."""
    layer = {
        "execution_status": "not_performed",
        "verdict": "not_checked",
        "method": "session.default_no_reviewer",
        "version": "1.0.0",
        "limitation": "content_review_not_performed",
    }
    return {
        "verification_id": f"ver_{claim_id.removeprefix('clm_')}",
        "claim_id": claim_id,
        "question_id": question_id,
        "layers": {
            "formal": dict(layer),
            "content": dict(layer),
            "reasoning": dict(layer),
            "independent": dict(layer),
        },
    }


def build_turn_evidence_graph(
    *, investigation_id: str, tenant_id: str, user_id: str, policy_version: str,
    question_graph: Any, envelopes: Sequence[Mapping[str, Any]],
    answer_text: str, model: str = "", as_of: datetime | None = None,
    evidence_graph_id: str | None = None,
) -> EvidenceGraph:
    """Assemble the evidence graph of one finished turn."""
    moment = as_of or datetime.now(UTC)
    graph = EvidenceGraph(
        evidence_graph_id=evidence_graph_id or f"evg_{investigation_id.removeprefix('inv_')}",
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=1,
        as_of=moment,
        status="building",
        policy_version=policy_version,
    )
    observations: list[Observation] = []
    for envelope in envelopes:
        observation = observation_from_envelope(
            envelope, investigation_id=investigation_id,
            tenant_id=tenant_id, user_id=user_id)
        if observation is not None:
            observations.append(observation)
    for observation in observations:
        graph.add_observation(observation)
    if not observations:
        # 没有证据就没有 Claim：空图必须让停止门看见"证据为空"，而不是造一个
        # 看起来完整、实则无引用的结论。
        graph.status = "active"
        return graph

    questions = list(getattr(question_graph, "questions", []) or [])
    required = [item for item in questions if str(getattr(item, "requirement", "")) == "required"]
    statement = LocalizedText(zh=answer_text or "", en=answer_text or "")
    for index, question in enumerate(required or questions[:1]):
        question_id = str(getattr(question, "question_id", "") or f"q_{index}")
        claim_types = tuple(
            getattr(getattr(question, "required_evidence", None), "claim_types", ()) or ())
        claim_type = str(claim_types[0] if claim_types else "scene_attribute")
        evidence_ids = [item.observation_id for item in observations]
        claim_id = f"clm_{investigation_id.removeprefix('inv_')}_{index}"
        citation_ids = [f"cit_{investigation_id.removeprefix('inv_')}_{index}"]
        verification_id = f"ver_{investigation_id.removeprefix('inv_')}_{index}"
        policy = ClaimPolicy(
            claim_type=claim_type,
            policy_ref=policy_version,
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="measurement_not_required_for_this_claim",
                text=LocalizedText(
                    zh="本轮未要求定量测量；测量政策由具体 Claim 类型决定。",
                    en="This turn did not require a quantitative measurement; the measurement "
                        "policy belongs to the concrete claim type.",
                ),
            ),
            negative_assessment_ref=None,
            triplet_required=False,
        )
        claim = Claim(
            claim_id=claim_id,
            claim_key=f"clk_{investigation_id.removeprefix('inv_')}_{index}",
            revision=1,
            supersedes=[],
            as_of=moment,
            recorded_at=moment,
            statement=statement,
            claim_type=claim_type,
            # 没有复核就没有"已确认"：内容复核由 T172 接线。
            status="suspected",
            lifecycle_state="active",
            scope=Scope(
                source_ids=sorted({item.source_id for item in observations}),
                windows=[item.window for item in observations],
                rois=[item.roi for item in observations],
            ),
            question_ids=[question_id],
            evidence_ids=evidence_ids,
            citation_ids=citation_ids,
            evidence_policy=policy,
            verification_ids=[verification_id],
            # 只有内容复核确认引用支持（citation.content_support="supported"）
            # 之后，这条 Claim 才能进入正文。在此之前它只是候选：EvidenceGraph
            # 的契约明确拒绝"引用尚未被内容复核"的正文 Claim。
            body_eligible=False,
            correction=None,
        )
        citation = Citation(
            citation_id=citation_ids[0],
            claim_id=claim_id,
            evidence_refs=[EvidenceRef(kind="observation", id=item.observation_id)
                           for item in observations],
            locators=[CitationLocator(
                source_id=item.source_id,
                window=item.window,
                frame_refs=[CitationFrameRef(
                    t=point.t, frame_no=point.frame_no, source_frame=point.source_frame)
                    for point in item.timestamps[:8]],
                roi=item.roi,
                artifact_ref=None,
                access_state="not_checked",
            ) for item in observations],
            content_support="not_checked",
            verification_ids=[verification_id],
        )
        # 引用与复核记录必须先于 Claim 落图：Claim 的校验要求它们已存在。
        graph.add_citation(citation)
        graph.verifications.append(_verification_record(claim_id, question_id))
        graph.add_claim(claim)
    graph.head_claim_ids = [item.claim_id for item in graph.claims]
    graph.status = "active"
    return graph
