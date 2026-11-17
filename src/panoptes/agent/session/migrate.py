"""043 T021: deterministic, one-way legacy session projections.

The adapter reads legacy InvestigationState/ReAct working-set payloads and session
slots and returns a new WorkingSet *projection*.  It never writes a database or an
event, never allocates a trace sequence, and never treats the new snapshot's
revision 1 as a recovered legacy revision.  Legacy Trace rows are delegated to
041's read-only projector; in particular pending and ``plan_executed`` records do
not become execution evidence here.

Losses are data, not log messages.  Unknown revisions, provenance, timestamps and
cost dimensions stay null/unknown.  Fingerprint mismatches and withdrawals are
recorded against dependent references only; ``behavior_context`` applies the same
filter to every consumer so unapproved, stale or withdrawn negative memory cannot
silently influence later planning.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .. import run_events
from ..intent_models import Slots
from ..loop import coverage as legacy_coverage
from ..loop.state import InvestigationState
from .budget import DIMENSION_UNITS, DIMENSIONS
from .contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
    Reason,
    TaskContract,
)
from .state import (
    ArtifactRef,
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    Entity,
    EntityGraph,
    EntityTimeline,
    EvidenceGraphRef,
    EvidenceUnitRef,
    Fingerprint,
    Hypothesis,
    HypothesisSet,
    Invalidation,
    TaskContractRef,
    TraceRef,
    Tracklet,
    TrackletPoint,
    WorkingSet,
)

_MIGRATION_ID = "session-legacy-read-v1"
_PARTITIONS = ("inspected", "measured", "sampled", "indexed", "failed", "unknown")
_ACTIVE_PARTITIONS = _PARTITIONS[:-1]
_TRACE_TYPES = ("planned", "revised", "executed", "observed", "finished", "rejected")
_FINGERPRINT_ITEMS = (
    "content_hash",
    "timebase_version",
    "index_version",
    "criteria_version",
    "model_profile_id",
    "tool_versions",
    "prompt_version",
)
_COST_KINDS = {"direct_model", "indirect_model", "tool", "local_compute", "media_decode", "storage"}
_ID_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


class LegacyMigrationError(ValueError):
    """A safe fail-closed migration error; raw legacy payloads are not echoed."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class _Losses:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], dict[str, str]] = {}

    def add(self, code: str, source_path: str, policy: str = "null_not_fabricated") -> None:
        key = (code, source_path, policy)
        self._items[key] = {"code": code, "source_path": source_path, "policy": policy}

    def extend(self, values: Iterable[Mapping[str, Any]]) -> None:
        for value in values:
            self.add(
                str(value.get("code") or "legacy_information_loss"),
                str(value.get("source_path") or "$"),
                str(value.get("policy") or "null_not_fabricated"),
            )

    def tuple(self) -> tuple[dict[str, str], ...]:
        return tuple(self._items[key] for key in sorted(self._items))


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, InvestigationState):
        return copy.deepcopy(value.to_dict())
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return str(value)


def _canonical(value: Any) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(*parts: Any, length: int = 24) -> str:
    return hashlib.sha256(_canonical(parts).encode("utf-8")).hexdigest()[:length]


def _identifier(prefix: str, *parts: Any) -> str:
    return f"{prefix}{_digest(*parts)}"


def _mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, InvestigationState):
        return value.to_dict()
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="python")
    if not isinstance(value, Mapping):
        raise LegacyMigrationError("legacy_mapping_required")
    return copy.deepcopy(dict(value))


def _items(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (str, bytes, Mapping)):
        return [value]
    return list(value)


def _number(value: Any) -> float | int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)) and value >= 0:
        return value
    return None


def _instant(value: Any, fallback: datetime, losses: _Losses, path: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = fallback
            losses.add("occurred_at_approximated", path, "original_preserved")
        else:
            if parsed.tzinfo is None:
                parsed = fallback
                losses.add("occurred_at_approximated", path, "original_preserved")
    else:
        parsed = fallback
        losses.add("occurred_at_approximated", path, "original_preserved")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _optional_instant(value: Any, losses: _Losses, path: str) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if not isinstance(value, datetime) else value
    except ValueError:
        losses.add("occurred_at_unavailable", path)
        return None
    if parsed.tzinfo is None:
        losses.add("occurred_at_unavailable", path)
        return None
    return parsed.astimezone(UTC)


def _reason(code: str, zh: str, en: str, *evidence_ids: str) -> Reason:
    return Reason(code=code, text=LocalizedText(zh=zh, en=en), evidence_ids=tuple(evidence_ids))


def _localized(zh: Any, en: Any, *, fallback_zh: str, fallback_en: str) -> LocalizedText:
    left = str(zh or "").strip() or fallback_zh
    right = str(en or "").strip() or fallback_en
    return LocalizedText(zh=left, en=right)


def _question_id(raw: Any) -> str:
    value = str(raw or "").strip()
    if value.startswith("q_") and re.fullmatch(r"q_[A-Za-z0-9_-]+", value):
        return value
    if value.startswith("subq_") and re.fullmatch(r"subq_[A-Za-z0-9_-]+", value):
        return "q_" + value
    safe = _ID_SAFE.sub("_", value)
    if safe and safe[0].isascii() and safe[0].isalnum():
        return "q_" + safe
    return _identifier("q_legacy_", value)


def _fingerprint(value: Any, source_id: str) -> Fingerprint:
    raw = _mapping(value)
    tools = raw.get("tool_versions", raw.get("tools"))
    if isinstance(tools, Mapping):
        tool_versions = {str(key): str(item or "unknown") for key, item in tools.items()}
    elif tools:
        tool_versions = {"legacy_tools": str(tools)}
    else:
        tool_versions = {"legacy_tools": "unknown"}
    if not tool_versions:
        tool_versions = {"legacy_tools": "unknown"}
    return Fingerprint(
        source_id=source_id,
        content_hash=str(raw.get("content_hash") or raw.get("content_sha256") or "unknown_content"),
        timebase_version=str(raw.get("timebase_version") or raw.get("timebase") or "unknown"),
        index_version=str(raw.get("index_version") or raw.get("index") or "unknown"),
        criteria_version=str(raw.get("criteria_version") or raw.get("criteria") or "unknown"),
        model_profile_id=str(raw.get("model_profile_id") or raw.get("model") or "unknown"),
        tool_versions=tool_versions,
        prompt_version=str(raw.get("prompt_version") or raw.get("prompt") or "unknown"),
    )


def _fp_dict(value: Fingerprint) -> dict[str, Any]:
    return value.model_dump(mode="json", exclude={"source_id"})


def _same_fp(left: Fingerprint, right: Fingerprint) -> bool:
    return _fp_dict(left) == _fp_dict(right)


def _trace_projection(
    records: Iterable[Mapping[str, Any]],
    *,
    tenant_id: str,
    user_id: str,
    supplied_cursor: TraceRef | Mapping[str, Any] | None,
    losses: _Losses,
) -> tuple[TraceRef, dict[str, int], list[dict[str, Any]], bool]:
    raw = [dict(item) for item in records]
    if supplied_cursor is not None:
        cursor = supplied_cursor if isinstance(supplied_cursor, TraceRef) else TraceRef.model_validate(supplied_cursor)
        if raw:
            raise LegacyMigrationError("trace_cursor_and_legacy_events_are_exclusive")
        return cursor, {name: 0 for name in _TRACE_TYPES}, [], False

    if not raw:
        raise LegacyMigrationError("trace_upstream_unavailable")
    if all(item.get("schema_version") == run_events.TRACE_CONTRACT_VERSION for item in raw):
        events = copy.deepcopy(raw)
    else:
        try:
            events = run_events.project_legacy_run_events(raw, tenant_id=tenant_id, user_id=user_id)
        except (TypeError, ValueError, run_events.TraceEventError) as exc:
            raise LegacyMigrationError("legacy_trace_projection_failed") from exc
    summary = {name: 0 for name in _TRACE_TYPES}
    for event in events:
        event_type = str(event.get("event_type") or "")
        if event_type in summary:
            summary[event_type] += 1
        origin = event.get("origin") or {}
        losses.extend(origin.get("losses") or [])
        if event.get("working_set_revision") is None:
            losses.add("working_set_revision_unavailable", "$.working_set_revision")
    if not any(event.get("event_type") == "planned" for event in events):
        raise LegacyMigrationError("planned_trace_event_required")
    last = max(events, key=lambda item: (int(item.get("seq") or 0), str(item.get("event_id") or "")))
    cursor = TraceRef.after_planned(
        trace_id=str(last["trace_id"]),
        run_id=str(last["run_id"]),
        contract_version=str(last.get("schema_version") or run_events.TRACE_CONTRACT_VERSION),
        last_event_id=str(last["event_id"]),
        last_seq=int(last["seq"]),
    )
    return cursor, summary, events, True


def _slots_payload(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    raw = _mapping(value)
    nested = raw.get("slots")
    try:
        slots = value if isinstance(value, Slots) else Slots.model_validate(nested or raw)
    except (TypeError, ValueError) as exc:
        raise LegacyMigrationError("invalid_session_slots") from exc
    result = slots.model_dump(mode="json")
    for key in ("intent", "hard_constraints", "soft_constraints", "missing_slots"):
        if key in raw:
            result[key] = _plain(raw[key])
    return result


def _claim_projections(
    findings: Iterable[Mapping[str, Any]],
    *,
    source_id: str,
    source_label: str,
    withdrawn: set[str],
    losses: _Losses,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    claims: list[dict[str, Any]] = []
    claim_sources: dict[str, str] = {}
    for index, item in enumerate(findings):
        raw = _mapping(item)
        path = f"$.{source_label}[{index}]"
        claim_id = str(raw.get("claim_id") or raw.get("finding_id") or "").strip()
        if not claim_id:
            claim_id = _identifier("fnd_legacy_", path, raw)
            losses.add("claim_id_unavailable", path + ".finding_id", "surrogate_unverified")
        source = str(raw.get("source_id") or source_id)
        claim_sources[claim_id] = source
        revision = raw.get("revision")
        known_revision = isinstance(revision, int) and not isinstance(revision, bool) and revision >= 1
        if not known_revision:
            revision = None
            losses.add("claim_revision_unavailable", path + ".revision")
        evidence_ids: list[str] = []
        for pointer in raw.get("evidence_ids", raw.get("evidence", [])) or []:
            if isinstance(pointer, Mapping):
                observation_id = str(pointer.get("observation_id") or "").strip()
                if observation_id:
                    evidence_ids.append(observation_id)
            elif str(pointer).strip():
                evidence_ids.append(str(pointer).strip())
        evidence_ids = list(dict.fromkeys(evidence_ids))
        if not evidence_ids:
            losses.add("claim_evidence_unavailable", path + ".evidence")
        statement = raw.get("statement") if isinstance(raw.get("statement"), Mapping) else {}
        lifecycle = str(raw.get("lifecycle_state") or "active")
        if raw.get("deleted_at") or claim_id in withdrawn or f"claim:{claim_id}" in withdrawn:
            lifecycle = "withdrawn"
        status = str(raw.get("status") or "unreviewed")
        if status not in {"confirmed", "suspected", "unreviewed"}:
            status = "unreviewed"
            losses.add("claim_status_unknown", path + ".status", "unreviewed_not_promoted")
        claim_key = str(raw.get("claim_key") or f"legacy:{claim_id}")
        claim = {
            "claim_id": claim_id,
            "legacy_claim_key": claim_key,
            "revision": revision,
            "supersedes": [str(item) for item in raw.get("supersedes", []) or []],
            "as_of": raw.get("as_of"),
            "statement": {
                "zh": str(statement.get("zh") or raw.get("statement_zh") or "旧结论（原文缺失）"),
                "en": str(statement.get("en") or raw.get("statement_en") or "Legacy conclusion (text unavailable)"),
            },
            "kind": str(raw.get("kind") or raw.get("claim_type") or "other"),
            "status": status,
            "lifecycle_state": lifecycle,
            "question_ids": [str(item) for item in raw.get("question_ids", []) or []],
            "evidence_ids": evidence_ids,
            "citation_ids": [str(item) for item in raw.get("citation_ids", []) or []],
            "verification_ids": [str(item) for item in raw.get("verification_ids", []) or []],
            "body_eligible": False,
            "provenance": {
                "source": source_label,
                "source_id": str(raw.get("provenance", {}).get("source_id") or claim_id)
                if isinstance(raw.get("provenance"), Mapping)
                else claim_id,
                "source_path": path,
                "revision_status": "known" if known_revision else "unknown",
                "verification_status": "legacy_unverified",
                "trace_event_id": raw.get("trace_event_id"),
            },
            "available_fields": {
                key: _plain(raw[key]) for key in ("review", "conflict", "correction", "evidence_policy") if key in raw
            },
        }
        claims.append(claim)
    claims.sort(key=lambda item: (item["legacy_claim_key"], item["claim_id"]))
    return claims, claim_sources


def _question_graph(
    contract: TaskContract,
    state: Mapping[str, Any],
    slots: Mapping[str, Any],
    claims: list[dict[str, Any]],
    *,
    as_of: datetime,
    losses: _Losses,
) -> tuple[QuestionGraph, dict[str, str]]:
    inv = contract.investigation_id
    question = state.get("question") if isinstance(state.get("question"), Mapping) else {}
    raw_questions = list(question.get("sub_questions") or [])
    known = {str(item.get("sub_question_id") or "") for item in raw_questions if isinstance(item, Mapping)}
    for item in state.get("open_questions") or []:
        if isinstance(item, Mapping) and str(item.get("sub_question_id") or "") not in known:
            raw_questions.append(item)
            known.add(str(item.get("sub_question_id") or ""))
    claims_by_id = {item["claim_id"]: item for item in claims}
    measurement_reason = _reason(
        "legacy_measurement_not_required",
        "旧问题迁移不补造测量判据。",
        "Legacy question migration does not invent a measurement criterion.",
    )

    def node(
        question_id: str,
        text: LocalizedText,
        status: str,
        evidence: tuple[str, ...],
        parent_id: str | None,
        reason: Reason | None = None,
        reopened: str | None = None,
    ) -> QuestionNode:
        return QuestionNode(
            question_id=question_id,
            parent_id=parent_id,
            text=text,
            requirement="required",
            dependencies=(),
            acceptance_criteria=(
                AcceptanceCriterion(
                    criterion_id="crit_legacy_answer",
                    kind="answer",
                    description=_localized(
                        "回答旧子问题", "Answer the legacy child question", fallback_zh="", fallback_en=""
                    ),
                    evidence_policy_ref=contract.evidence_policy.claim_policies[0].policy_ref,
                    expression_ref=None,
                ),
            ),
            required_evidence=RequiredEvidence(
                claim_types=("other",),
                observation_kinds=("visual",),
                measurement_requirement="not_applicable",
                measurement_not_applicable_reason=measurement_reason,
                control_policy_ref=None,
                min_independent_sources=1,
            ),
            delivery_ids=tuple(item.delivery_id for item in contract.delivery_requirements)
            if parent_id is None
            else (),
            allowed_terminal_states=("satisfied", "falsified"),
            status=status,
            status_reason=reason,
            reopened_from_question_id=reopened,
            evidence_ids=evidence,
        )

    legacy_status = str(state.get("status") or "created")
    root_status = "pending" if legacy_status == "created" and not state else "investigating"
    if legacy_status == "answered":
        losses.add("legacy_terminal_not_acceptance_proof", "$.status", "summary_only")
    goal = contract.goal
    nodes = [node("q_root", LocalizedText(zh=goal.zh, en=goal.en), root_status, (), None)]
    id_map = {"q_root": "q_root"}
    for index, raw in enumerate(raw_questions):
        original_id = str(raw.get("sub_question_id") or raw.get("question_id") or f"child_{index + 1}")
        qid = _question_id(original_id)
        if qid in id_map:
            qid = _identifier("q_legacy_", original_id, index)
        id_map[original_id] = qid
        text = _localized(
            raw.get("question_zh"),
            raw.get("question_en"),
            fallback_zh="旧子问题",
            fallback_en="Legacy child question",
        )
        source_status = str(raw.get("status") or "open")
        evidence: list[str] = []
        withdrawn_answer = False
        for claim_id in raw.get("answered_by_claim_ids", []) or []:
            claim = claims_by_id.get(str(claim_id))
            if claim is not None:
                evidence.extend(claim["evidence_ids"])
                withdrawn_answer = withdrawn_answer or claim["lifecycle_state"] == "withdrawn"
        if withdrawn_answer:
            status = "investigating"
            reason = _reason(
                "evidence_withdrawn",
                "旧子问题依赖的 Claim 已撤回，重新调查。",
                "A Claim supporting this legacy question was withdrawn; investigation is reopened.",
                *evidence,
            )
            reopened: str | None = qid
        elif source_status == "answered":
            status = "satisfied" if evidence else "investigating"
            reason = None
            reopened = None
            if not evidence:
                losses.add("question_answer_provenance_unavailable", f"$.question.sub_questions[{index}]")
        elif source_status == "falsified":
            status = "falsified" if evidence else "investigating"
            reason = None
            reopened = None
            if not evidence:
                losses.add("question_falsification_evidence_unavailable", f"$.question.sub_questions[{index}]")
        else:
            status = "investigating" if root_status == "investigating" else "pending"
            reason = None
            reopened = None
        nodes.append(node(qid, text, status, tuple(dict.fromkeys(evidence)), "q_root", reason, reopened))
    graph = QuestionGraph(
        question_graph_id=_identifier("qg_legacy_", inv, [item.question_id for item in nodes]),
        investigation_id=inv,
        revision=1,
        as_of=as_of,
        supersedes_graph_id=None,
        root_question_ids=("q_root",),
        questions=tuple(nodes),
        status="open",
    )
    return graph, id_map


def _entity_graph(
    contract: TaskContract,
    state: Mapping[str, Any],
    *,
    source_id: str,
    as_of: datetime,
    withdrawn: set[str],
    losses: _Losses,
    legacy: dict[str, Any],
) -> tuple[EntityGraph, dict[str, str], dict[str, str], dict[str, str]]:
    inv = contract.investigation_id
    entities: list[Entity] = []
    tracklets: list[Tracklet] = []
    timelines: list[EntityTimeline] = []
    entity_sources: dict[str, str] = {}
    tracklet_sources: dict[str, str] = {}
    instance_sources: dict[str, str] = {}
    for index, item in enumerate(state.get("entities") or []):
        raw = _mapping(item)
        path = f"$.entities[{index}]"
        entity_id = str(raw.get("entity_id") or _identifier("ent_legacy_", path, raw))
        points: list[TrackletPoint] = []
        observation_ids: list[str] = []
        for point in raw.get("track") or []:
            if not isinstance(point, Mapping):
                continue
            t = _number(point.get("t"))
            bbox = point.get("bbox")
            if t is None or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                losses.add("entity_track_point_invalid", path + ".track", "quarantined")
                continue
            try:
                x, y, width, height = (float(value) for value in bbox)
            except (TypeError, ValueError):
                losses.add("entity_track_point_invalid", path + ".track", "quarantined")
                continue
            if width <= 0 or height <= 0:
                losses.add("entity_track_point_invalid", path + ".track", "quarantined")
                continue
            points.append(
                TrackletPoint(
                    t=float(t),
                    frame_no=point.get("frame", point.get("frame_no")),
                    bbox=(x, y, x + width, y + height),
                    coordinate_space="pixel_xyxy",
                )
            )
            observation_id = str(point.get("observation_id") or "").strip()
            if observation_id:
                observation_ids.append(observation_id)
        for evidence_id in raw.get("evidence_ids", []) or []:
            if str(evidence_id).strip():
                observation_ids.append(str(evidence_id).strip())
        observation_ids = list(dict.fromkeys(observation_ids))
        if not points or not observation_ids:
            losses.add("entity_provenance_unavailable", path, "quarantined")
            continue
        points.sort(key=lambda point: (point.t, point.frame_no if point.frame_no is not None else -1))
        tracklet_id = str(raw.get("tracklet_id") or _identifier("trk_legacy_", inv, entity_id))
        consistency = str(raw.get("consistency") or "unknown")
        continuity = {"consistent": "continuous", "broken": "broken"}.get(consistency, "unknown")
        track_status = (
            "withdrawn"
            if entity_id in withdrawn or tracklet_id in withdrawn
            else ("broken" if consistency == "broken" else "active" if consistency == "consistent" else "candidate")
        )
        tracklet = Tracklet(
            tracklet_id=tracklet_id,
            entity_id=entity_id,
            video_id=source_id,
            points=tuple(points),
            observation_ids=tuple(observation_ids),
            status=track_status,
            continuity_candidates=(),
        )
        tracklets.append(tracklet)
        label = _localized(
            raw.get("appearance_zh"),
            raw.get("appearance_en"),
            fallback_zh="匿名实体",
            fallback_en="Anonymous entity",
        )
        if not raw.get("appearance_zh") or not raw.get("appearance_en"):
            losses.add("entity_appearance_unavailable", path, "summary_only")
        entity = Entity(
            entity_id=entity_id,
            video_id=source_id,
            cls=str(raw.get("cls") or raw.get("class") or "object"),
            anonymous_label=label,
            first_t=points[0].t,
            last_t=points[-1].t,
            tracklet_ids=(tracklet_id,),
            appearance_candidate_ids=(),
            merged_into=raw.get("merged_into"),
            continuity=continuity,
            evidence_ids=tuple(observation_ids),
        )
        entities.append(entity)
        entity_sources[entity_id] = source_id
        tracklet_sources[tracklet_id] = source_id
        for point in raw.get("track") or []:
            if not isinstance(point, Mapping):
                continue
            t = _number(point.get("t"))
            evidence_id = str(point.get("observation_id") or observation_ids[0])
            if t is None:
                continue
            timelines.append(
                EntityTimeline(
                    entity_id=entity_id,
                    state="visible",
                    t=float(t),
                    evidence_ids=(evidence_id,),
                    confidence=None,
                    base_confidence=None,
                    source="observed",
                    cross_shot=False,
                    note=None,
                )
            )
    for index, raw in enumerate(state.get("timelines") or []):
        item = _mapping(raw)
        entity_id = str(item.get("entity_id") or "")
        if entity_id not in entity_sources:
            losses.add("timeline_entity_unavailable", f"$.timelines[{index}]", "quarantined")
            continue
        evidence = tuple(str(value) for value in item.get("evidence_ids", []) or [] if str(value))
        t = _number(item.get("t"))
        if not evidence or t is None:
            losses.add("timeline_provenance_unavailable", f"$.timelines[{index}]", "quarantined")
            continue
        timelines.append(
            EntityTimeline(
                entity_id=entity_id,
                state=str(item.get("state") or "lost"),
                t=float(t),
                evidence_ids=evidence,
                confidence=item.get("confidence"),
                base_confidence=item.get("base_confidence"),
                source=str(item.get("source") or "inferred"),
                cross_shot=bool(item.get("cross_shot", False)),
                note=item.get("note"),
            )
        )

    raw_ledger = state.get("instance_ledger") or state.get("ledger") or {}
    raw_instances = state.get("instances") or raw_ledger.get("instances") or []
    instances: list[dict[str, Any]] = []
    measurement_projections: dict[str, Any] = {}
    for index, item in enumerate(raw_instances):
        raw = _mapping(item)
        path = f"$.instance_ledger.instances[{index}]"
        instance_id = str(raw.get("instance_id") or _identifier("inst_legacy_", path, raw))
        evidence = [str(value) for value in raw.get("evidence_ids", raw.get("evidence", [])) or [] if str(value)]
        start, end = _number(raw.get("t_start")), _number(raw.get("t_end"))
        if not evidence or start is None or end is None or end <= 0 or float(end) < float(start):
            losses.add("instance_provenance_unavailable", path, "quarantined")
            continue
        if raw.get("measurement") is not None and not raw.get("measurement_id"):
            measurement_projections[instance_id] = _plain(raw["measurement"])
            losses.add("measurement_identity_unavailable", path + ".measurement", "summary_only")
        split_reason = raw.get("split_reason")
        if isinstance(split_reason, str) and split_reason.strip():
            split = _reason("legacy_instance_split", split_reason, split_reason)
        elif isinstance(split_reason, Mapping):
            split = split_reason
        else:
            split = None
        boundary = raw.get("boundary") if isinstance(raw.get("boundary"), Mapping) else {}
        unknowns = list(raw.get("unknowns") or [])
        if not unknowns:
            unknowns = [
                _reason(
                    "legacy_instance_unverified",
                    "旧实例仅作候选迁移，不补写动作过程、结果或行为者归因。",
                    "The legacy instance is a candidate only; activity, outcome and actor attribution are not invented.",
                    *evidence,
                ).model_dump(mode="json")
            ]
        criteria = str(raw.get("action_criteria_ref") or raw.get("method") or "unknown")
        if criteria == "unknown":
            losses.add("instance_criteria_unavailable", path + ".method")
        instances.append(
            {
                "instance_id": instance_id,
                "kind": str(raw.get("kind") or "unknown"),
                "t_start": float(start),
                "t_end": float(end),
                "actor_entity_id": raw.get("actor_entity_id"),
                "actor_candidate_ids": [str(value) for value in raw.get("actor_candidate_ids", []) or []],
                "action_criteria_ref": criteria
                if criteria.startswith("legacy:")
                else (criteria if raw.get("action_criteria_ref") else f"legacy:{criteria}"),
                "measurement_id": raw.get("measurement_id"),
                "evidence_ids": evidence,
                "alternative_hypothesis_ids": [str(value) for value in raw.get("alternative_hypothesis_ids", []) or []],
                "merged_from": [str(value) for value in raw.get("merged_from", []) or []],
                "split_reason": split,
                "boundary": {
                    "t_start_uncertainty_s": _number(
                        boundary.get("t_start_uncertainty_s", boundary.get("t0_uncertainty_s"))
                    ),
                    "t_end_uncertainty_s": _number(
                        boundary.get("t_end_uncertainty_s", boundary.get("t1_uncertainty_s"))
                    ),
                    "continuous": bool(boundary.get("continuous", False)),
                    "candidate_t_start": float(start),
                    "candidate_t_end": float(end),
                    "start_interval": boundary.get("start_interval"),
                    "end_interval": boundary.get("end_interval"),
                },
                "ordinal_map": [],
                "activity_status": str(raw.get("activity_status") or "candidate"),
                "activity_observed": raw.get("activity_observed"),
                "outcome_observed": raw.get("outcome_observed"),
                "outcome_status": str(raw.get("outcome_status") or "not_assessed"),
                "end_visibility": str(raw.get("end_visibility") or "unknown"),
                "phase_evidence": _plain(
                    raw.get("phase_evidence")
                    or {
                        "before_state": [],
                        "process": [],
                        "after_state": [],
                        "counter_evidence": [],
                    }
                ),
                "state_confidence": _plain(
                    raw.get("state_confidence")
                    or {
                        "level": "not_applicable",
                        "policy_ref": "legacy-projection@1",
                        "basis": [
                            {
                                "zh": "旧实例没有可升级的政策置信度。",
                                "en": "The legacy instance has no policy-backed confidence upgrade.",
                            }
                        ],
                        "content_verification_status": "not_performed",
                        "calibration_ref": None,
                        "producer_score": None,
                        "producer_score_semantics": "not_provided",
                    }
                ),
                "boundary_refinement_ids": [],
                "unknowns": unknowns,
            }
        )
        instance_sources[instance_id] = source_id
    ordinals: dict[str, int] = {}
    for instance in sorted(
        instances, key=lambda item: (item["kind"], item["t_start"], item["t_end"], item["instance_id"])
    ):
        ordinals[instance["kind"]] = ordinals.get(instance["kind"], 0) + 1
        instance["ordinal_map"] = [
            {
                "ordinal": ordinals[instance["kind"]],
                "instance_id": instance["instance_id"],
                "as_of": as_of.isoformat(),
            }
        ]
    legacy["instance_measurements"] = measurement_projections
    graph = EntityGraph(
        entity_graph_id=_identifier("eg_legacy_", inv, [item.entity_id for item in entities]),
        investigation_id=inv,
        revision=1,
        as_of=as_of,
        status="building",
        entities=tuple(entities),
        tracklets=tuple(tracklets),
        regions=tuple(_plain(state.get("regions") or [])),
        timelines=tuple(sorted(timelines, key=lambda item: (item.entity_id, item.t))),
        instances=tuple(instances),
        relation_ids=tuple(str(value) for value in state.get("relation_ids", []) or []),
        count_semantics=CountSemantics(
            detection_count=None,
            unique_tracklet_count=len(tracklets) if state.get("entities") is not None else None,
            candidate_entity_count=len(entities) if state.get("entities") is not None else None,
            dedupe_policy="legacy_projection_unverified",
            fragmentation_policy="legacy_consistency_preserved",
        ),
    )
    return graph, entity_sources, tracklet_sources, instance_sources


def _hypothesis_set(
    contract: TaskContract,
    state: Mapping[str, Any],
    *,
    source_id: str,
    question_ids: Mapping[str, str],
    as_of: datetime,
    withdrawn: set[str],
    losses: _Losses,
) -> tuple[HypothesisSet, dict[str, str]]:
    hypotheses: list[Hypothesis] = []
    sources: dict[str, str] = {}

    def source_hypothesis_id(raw: Mapping[str, Any], path: str) -> str:
        return str(raw.get("hypothesis_id") or _identifier("hyp_legacy_", path, raw))

    known_hypothesis_ids = {
        source_hypothesis_id(_mapping(item), path)
        for collection, prefix in (
            (state.get("falsified") or [], "$.falsified"),
            (state.get("hypotheses") or [], "$.hypotheses"),
        )
        for index, item in enumerate(collection)
        for path in [f"{prefix}[{index}]"]
    }

    def alternatives(raw: Mapping[str, Any], path: str) -> tuple[str, ...]:
        values = tuple(str(value) for value in raw.get("alternative_hypothesis_ids", []) or [])
        missing = sorted(set(values) - known_hypothesis_ids)
        if missing:
            losses.add("hypothesis_alternative_unavailable", path + ".alternative_hypothesis_ids", "quarantined")
        return tuple(value for value in values if value in known_hypothesis_ids)

    for index, item in enumerate(state.get("falsified") or []):
        raw = _mapping(item)
        path = f"$.falsified[{index}]"
        hypothesis_id = source_hypothesis_id(raw, path)
        original_question = str(raw.get("question_id") or "q_root")
        qid = question_ids.get(original_question, original_question if original_question == "q_root" else "q_root")
        evidence = tuple(str(value) for value in raw.get("evidence_ids", []) or [] if str(value))
        if not evidence:
            losses.add("hypothesis_evidence_unavailable", path, "quarantined")
            continue
        at = _instant(raw.get("at"), as_of, losses, path + ".at")
        status = "withdrawn" if hypothesis_id in withdrawn else "falsified"
        hypotheses.append(
            Hypothesis(
                hypothesis_id=hypothesis_id,
                question_id=qid,
                statement=_localized(
                    raw.get("hypothesis_zh"),
                    raw.get("hypothesis_en"),
                    fallback_zh="旧假设",
                    fallback_en="Legacy hypothesis",
                ),
                status=status,
                support_evidence_ids=(),
                counter_evidence_ids=evidence,
                unknowns=(),
                alternative_hypothesis_ids=alternatives(raw, path),
                next_actions=(),
                mechanism_candidate=None,
                created_at=at,
                updated_at=at,
            )
        )
        sources[hypothesis_id] = source_id
    for index, item in enumerate(state.get("hypotheses") or []):
        raw = _mapping(item)
        path = f"$.hypotheses[{index}]"
        hypothesis_id = source_hypothesis_id(raw, path)
        original_question = str(raw.get("question_id") or "q_root")
        qid = question_ids.get(original_question, original_question if original_question == "q_root" else "q_root")
        status = str(raw.get("status") or "active")
        support = tuple(str(value) for value in raw.get("support_evidence_ids", []) or [])
        counter = tuple(str(value) for value in raw.get("counter_evidence_ids", []) or [])
        if status == "supported" and not support:
            status = "active"
            losses.add("hypothesis_support_unavailable", path, "unreviewed_not_promoted")
        if status == "falsified" and not counter:
            status = "active"
            losses.add("hypothesis_counter_evidence_unavailable", path, "unreviewed_not_promoted")
        if status == "undetermined" and not (raw.get("unknowns") and raw.get("next_actions")):
            status = "active"
            losses.add("hypothesis_falsification_plan_unavailable", path, "unreviewed_not_promoted")
        if hypothesis_id in withdrawn:
            status = "withdrawn"
        created = _instant(raw.get("created_at"), as_of, losses, path + ".created_at")
        updated = _instant(raw.get("updated_at"), created, losses, path + ".updated_at")
        try:
            hypothesis = Hypothesis(
                hypothesis_id=hypothesis_id,
                question_id=qid,
                statement=raw.get("statement")
                or _localized("旧假设", "Legacy hypothesis", fallback_zh="", fallback_en=""),
                status=status,
                support_evidence_ids=support,
                counter_evidence_ids=counter,
                unknowns=tuple(raw.get("unknowns") or []),
                alternative_hypothesis_ids=alternatives(raw, path),
                next_actions=tuple(raw.get("next_actions") or []),
                mechanism_candidate=raw.get("mechanism_candidate"),
                created_at=created,
                updated_at=updated,
            )
        except ValueError:
            losses.add("hypothesis_projection_invalid", path, "quarantined")
            continue
        hypotheses.append(hypothesis)
        sources[hypothesis_id] = source_id
    if hypotheses and all(item.status == "withdrawn" for item in hypotheses):
        set_status = "withdrawn"
    elif hypotheses and all(item.status in {"supported", "falsified", "withdrawn"} for item in hypotheses):
        set_status = "settled"
    else:
        set_status = "open"
    result = HypothesisSet(
        hypothesis_set_id=_identifier(
            "hs_legacy_", contract.investigation_id, [item.hypothesis_id for item in hypotheses]
        ),
        investigation_id=contract.investigation_id,
        revision=1,
        as_of=as_of,
        status=set_status,
        hypotheses=tuple(hypotheses),
        supersedes_set_id=None,
    )
    return result, sources


def _coverage_from_state(state: Mapping[str, Any], react: Any, source_id: str) -> dict[str, Any]:
    raw_react = _mapping(react)
    if "working_set" in raw_react and isinstance(raw_react["working_set"], Mapping):
        raw_react = raw_react["working_set"]
    if "coverage" in raw_react and isinstance(raw_react["coverage"], Mapping):
        raw_react = raw_react["coverage"]
    elif source_id in raw_react and isinstance(raw_react[source_id], Mapping):
        raw_react = raw_react[source_id]
    elif "video_id" in raw_react and "duration_s" not in raw_react:
        raw_react = {}
    base = _mapping(state.get("coverage"))
    duration = float(base.get("duration_s") or raw_react.get("duration_s") or 0.0)
    merged = legacy_coverage.empty(duration)
    if base:
        for lane in _ACTIVE_PARTITIONS:
            merged = legacy_coverage.merge(merged, {lane: base.get(lane) or []})
        merged["failed_history"] = copy.deepcopy(base.get("failed_history") or merged.get("failed") or [])
    for lane in _ACTIVE_PARTITIONS:
        merged = legacy_coverage.merge(merged, {lane: raw_react.get(lane) or []})
    if raw_react.get("failed_history"):
        merged["failed_history"] = copy.deepcopy(raw_react["failed_history"])
    return merged


def _observations_by_id(state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("observation_id")): _mapping(item)
        for item in state.get("observations") or []
        if isinstance(item, Mapping) and str(item.get("observation_id") or "")
    }


def _matching_observations(
    lane: str,
    span: Mapping[str, Any],
    observations: Mapping[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    start, end = float(span.get("t_start") or 0), float(span.get("t_end") or 0)
    matches = []
    for observation in observations.values():
        obs_span = observation.get("span") if isinstance(observation.get("span"), Mapping) else {}
        obs_start = float(obs_span.get("t_start", start) or 0)
        obs_end = float(obs_span.get("t_end", end) or 0)
        if obs_end <= start or obs_start >= end:
            continue
        delta = observation.get("coverage_delta") if isinstance(observation.get("coverage_delta"), Mapping) else {}
        if lane not in delta:
            continue
        matches.append(observation)
    return sorted(matches, key=lambda item: str(item.get("observation_id") or ""))


def _timestamps(observations: Iterable[Mapping[str, Any]], start: float, end: float) -> list[float]:
    points: set[float] = set()
    for observation in observations:
        for point in observation.get("timestamps", []) or []:
            value = point.get("t") if isinstance(point, Mapping) else point
            number = _number(value)
            if number is not None and start <= float(number) < end:
                points.add(float(number))
    return sorted(points)


def _max_gap(points: list[float], start: float, end: float) -> float | None:
    if not points:
        return None
    return max(
        [points[0] - start, *(right - left for left, right in zip(points, points[1:], strict=False)), end - points[-1]]
    )


def _coverage_cube(
    contract: TaskContract,
    state: Mapping[str, Any],
    coverage: Mapping[str, Any],
    *,
    source_id: str,
    as_of: datetime,
    losses: _Losses,
) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    observations = _observations_by_id(state)
    roi = contract.scope.rois[0].model_dump(mode="json")
    partitions: dict[str, list[dict[str, Any]]] = {name: [] for name in _PARTITIONS}
    provenance: dict[str, dict[str, dict[str, Any]]] = {source_id: {}}
    coverage_ids: list[str] = []

    def project(lane: str, span: Mapping[str, Any], *, history: bool = False) -> None:
        start, end = float(span.get("t_start") or 0), float(span.get("t_end") or 0)
        if end <= start:
            losses.add("coverage_span_invalid", f"$.coverage.{lane}", "quarantined")
            return
        matched = [] if lane == "unknown" else _matching_observations(lane, span, observations)
        observation_ids = [str(item["observation_id"]) for item in matched]
        points = _timestamps(matched, start, end)
        coverage_id = _identifier(
            "cov_legacy_",
            contract.investigation_id,
            source_id,
            lane,
            start,
            end,
            history,
            observation_ids,
        )
        if lane != "unknown":
            coverage_ids.append(coverage_id)
        if lane != "unknown" and not matched:
            losses.add("coverage_observation_provenance_unavailable", f"$.coverage.{lane}", "summary_only")
        if lane != "unknown" and not points:
            losses.add("coverage_frame_points_unavailable", f"$.coverage.{lane}", "null_not_fabricated")
        degraded = any(item.get("degraded") for item in matched)
        if lane == "unknown":
            semantic = "unknown"
        elif lane == "failed" or degraded:
            semantic = "failed"
        elif not matched:
            semantic = "unknown"
        elif lane in {"inspected", "sampled"}:
            semantic = "succeeded"
        else:
            semantic = "not_applicable"
        validity = (
            str(span.get("validity") or "unknown")
            if lane == "measured"
            else ("unknown" if lane in {"failed", "unknown"} else "not_applicable")
        )
        if lane == "measured" and validity not in {"valid", "invalid", "unknown"}:
            validity = "unknown"
        tool = str(matched[0].get("tool") or matched[0].get("op") or "") if matched else ""
        fields = matched[0].get("payload", {}).get("fields", {}) if matched else {}
        model = str(fields.get("model") or "") if isinstance(fields, Mapping) else ""
        prompt = str(fields.get("prompt_version") or "") if isinstance(fields, Mapping) else ""
        modality = "visual"
        if lane == "indexed":
            source = str(span.get("source") or "")
            modality = "asr" if source in {"speech", "asr"} else "metadata"
        coverage_ids_for_segment = [] if lane == "unknown" else [coverage_id]
        segment = {
            "t_start": start,
            "t_end": end,
            "question_id": "q_root",
            "coverage_ids": coverage_ids_for_segment,
            "timestamps": points,
            "max_gap_s": _max_gap(points, start, end),
            "roi": copy.deepcopy(roi),
            "modality": modality,
            "semantic_status": semantic,
            "measurement_validity": validity,
        }
        partitions[lane].append(segment)
        if lane != "unknown":
            provenance[source_id][coverage_id] = {
                "source_id": source_id,
                "lane": lane,
                "observation_ids": observation_ids,
                "tool": tool,
                "model_profile_id": model or None,
                "prompt_version": prompt or None,
                "criteria_version": str(span.get("method") or "") or None,
                "source_frame_verified": False,
                "t_start": start,
                "t_end": end,
                "history": history,
            }

    for lane in _PARTITIONS:
        for span in coverage.get(lane) or []:
            if isinstance(span, Mapping):
                project(lane, span)
    failed_history: list[dict[str, Any]] = []
    active_failed = partitions["failed"]
    partitions["failed"] = []
    for span in coverage.get("failed_history", coverage.get("failed", [])) or []:
        if isinstance(span, Mapping):
            before = len(partitions["failed"])
            project("failed", span, history=True)
            failed_history.extend(partitions["failed"][before:])
    partitions["failed"] = active_failed
    for lane in _PARTITIONS:
        partitions[lane].sort(key=lambda item: (item["t_start"], item["t_end"], item["coverage_ids"]))
    cube = {
        "coverage_cube_id": _identifier("cc_legacy_", contract.investigation_id, coverage_ids),
        "investigation_id": contract.investigation_id,
        "revision": 1,
        "as_of": as_of.isoformat(),
        "observation_ids": sorted(set(coverage_ids)),
        "partitions": partitions,
        "failed_history": failed_history,
        "negative_assessments": [],
    }
    return cube, provenance


def _usage_entry(
    raw_value: Mapping[str, Any],
    *,
    path: str,
    as_of: datetime,
    losses: _Losses,
    trace_event: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _mapping(raw_value)
    event = trace_event or {}
    usage = raw.get("usage") if isinstance(raw.get("usage"), Mapping) else {}
    supplied_unknown = set(usage.get("unknown_dimensions", []) or [])
    values: dict[str, Any] = {}
    aliases = {
        "model_calls": ("model_calls", "calls", "call_count"),
        "input_tokens": ("input_tokens",),
        "output_tokens": ("output_tokens",),
        "cpu_s": ("cpu_s",),
        "wall_s": ("wall_s",),
        "decoded_frames": ("decoded_frames", "frames"),
        "storage_bytes": ("storage_bytes",),
    }
    for dimension in DIMENSIONS:
        candidate: Any = None
        if dimension in usage:
            candidate = usage[dimension]
        elif dimension == "wall_s" and raw.get("wall_ms") is not None:
            milliseconds = _number(raw.get("wall_ms"))
            candidate = None if milliseconds is None else float(milliseconds) / 1000.0
        else:
            for key in aliases[dimension]:
                if key in raw:
                    candidate = raw[key]
                    break
        number = _number(candidate)
        if candidate is not None and number is None:
            losses.add("cost_usage_invalid", f"{path}.{dimension}", "unknown_not_zero")
        values[dimension] = number
    unknown = [
        name for name in DIMENSIONS if values[name] is None or (name in supplied_unknown and values[name] is None)
    ]
    entry_id = str(raw.get("entry_id") or "")
    if not re.fullmatch(r"cost_[A-Za-z0-9_-]+", entry_id):
        entry_id = _identifier("cost_legacy_", path, raw)
        losses.add("cost_entry_id_unavailable", path + ".entry_id", "surrogate_unverified")
    invocation_id = str(raw.get("tool_invocation_id") or raw.get("invocation_id") or event.get("invocation_id") or "")
    if not re.fullmatch(r"call_[A-Za-z0-9_-]+", invocation_id):
        invocation_id = _identifier("call_legacy_", path, raw)
        losses.add("invocation_id_unavailable", path + ".invocation_id", "surrogate_unverified")
    trace_event_id = str(raw.get("trace_event_id") or event.get("event_id") or "unknown")
    if trace_event_id == "unknown":
        losses.add("cost_trace_event_unavailable", path + ".trace_event_id")
    model = raw.get("model_profile_id", raw.get("model")) or None
    prompt = raw.get("prompt_version") or None
    kind = str(raw.get("kind") or "")
    if kind not in _COST_KINDS:
        kind = "direct_model" if model or str(raw.get("role") or "") == "vision" else "tool"
    recorded = _instant(raw.get("recorded_at", raw.get("at", event.get("recorded_at"))), as_of, losses, path + ".at")
    return {
        "entry_id": entry_id,
        "tool_invocation_id": invocation_id,
        "trace_event_id": trace_event_id,
        "kind": kind,
        "capability_id": str(
            raw.get("capability_id") or raw.get("capability") or raw.get("op") or raw.get("role") or "legacy.unknown"
        ),
        "model_profile_id": model,
        "prompt_version": prompt,
        "usage": values,
        "unknown_dimensions": unknown,
        "recorded_at": recorded.isoformat(),
    }


def _budget_ledger(
    contract: TaskContract,
    state: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
    *,
    as_of: datetime,
    losses: _Losses,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    raw_entries = list(state.get("cost_entries") or [])
    for index, raw in enumerate(raw_entries):
        entry = _usage_entry(_mapping(raw), path=f"$.cost_entries[{index}]", as_of=as_of, losses=losses)
        if entry["entry_id"] not in seen:
            entries.append(entry)
            seen.add(entry["entry_id"])
    for event in events:
        if event.get("event_type") != "finished":
            continue
        payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
        actual = payload.get("actual_cost")
        if not isinstance(actual, Mapping):
            continue
        for index, raw in enumerate(actual.get("entries") or []):
            entry = _usage_entry(
                _mapping(raw),
                path=f"$.trace[{event.get('event_id')}].actual_cost[{index}]",
                as_of=as_of,
                losses=losses,
                trace_event=event,
            )
            if entry["entry_id"] not in seen:
                entries.append(entry)
                seen.add(entry["entry_id"])
    legacy_budget = _mapping(state.get("budget"))
    legacy_dims = _mapping(legacy_budget.get("dims"))
    if "tokens" in legacy_dims:
        losses.add("legacy_token_budget_split_unavailable", "$.budget.dims.tokens", "summary_only")
    limits: dict[str, Any] = {}
    for dimension in DIMENSIONS:
        limit = getattr(contract.budget_limits, dimension)
        if limit is None:
            legacy_name = {"wall_s": "wall_s", "cpu_s": "cpu_s", "decoded_frames": "frames"}.get(dimension)
            if legacy_name and isinstance(legacy_dims.get(legacy_name), Mapping):
                limit = _number(legacy_dims[legacy_name].get("total"))
        if entries:
            values = [entry["usage"][dimension] for entry in entries]
            used = None if any(value is None for value in values) else sum(values)
        elif legacy_budget:
            legacy_name = {"wall_s": "wall_s", "cpu_s": "cpu_s", "decoded_frames": "frames"}.get(dimension)
            legacy_used = _number(legacy_dims.get(legacy_name, {}).get("used")) if legacy_name else None
            if legacy_used == 0 and limit == 0:
                used = 0
            elif legacy_used == 0 and dimension in {"wall_s", "cpu_s", "decoded_frames"}:
                used = 0
            else:
                used = None
                losses.add("cost_entries_unavailable", "$.cost_entries", "unknown_not_zero")
        else:
            used = None
        limits[dimension] = {
            "limit": limit,
            "used": used,
            "remaining": limit - used if limit is not None and used is not None else None,
            "unit": DIMENSION_UNITS[dimension],
        }
    stopped = bool(legacy_budget.get("stopped_by_budget", False))
    unknown_balance = any(item["used"] is None for item in limits.values())
    balance = "unknown" if unknown_balance else "exhausted" if stopped else "within_limit"
    expansions: list[dict[str, Any]] = []
    for index, raw in enumerate(legacy_budget.get("expansions") or []):
        item = _mapping(raw)
        approved_by = item.get("approved_by")
        approved_at = item.get("approved_at")
        approval_source = item.get("approval_source")
        if approval_source == "policy" and item.get("status") == "approved":
            approval_source = "tenant_policy"
        if approval_source not in {"user", "tenant_policy"} or not approved_by or not approved_at:
            losses.add("budget_expansion_provenance_unavailable", f"$.budget.expansions[{index}]", "summary_only")
            continue
        delta = {name: _number((item.get("delta") or {}).get(name)) for name in DIMENSIONS}
        expansions.append(
            {
                "expansion_id": str(item.get("expansion_id") or _identifier("exp_legacy_", index, item)),
                "delta": delta,
                "reason": {
                    "zh": str(item.get("why_zh") or "旧预算扩张"),
                    "en": str(item.get("why_en") or "Legacy budget expansion"),
                },
                "approval_source": approval_source,
                "approved_by": str(approved_by),
                "approved_at": approved_at,
            }
        )
    return {
        "budget_ledger_id": _identifier("bl_legacy_", contract.investigation_id, sorted(seen)),
        "investigation_id": contract.investigation_id,
        "revision": 1,
        "as_of": as_of.isoformat(),
        "limits": limits,
        "entries": entries,
        "expansions": expansions,
        "degradations": _plain(legacy_budget.get("degradations") or []),
        "balance_state": balance,
        "stopped_by_budget": stopped,
        "status": "exhausted" if stopped else "active",
    }


def _delivery_state(
    contract: TaskContract,
    state: Mapping[str, Any],
    extra_deliveries: Iterable[Mapping[str, Any]],
    claims: Iterable[Mapping[str, Any]],
    withdrawn: set[str],
    *,
    as_of: datetime,
    losses: _Losses,
) -> DeliveryState:
    raw_state = state.get("delivery_state") if isinstance(state.get("delivery_state"), Mapping) else {}
    raw_items = list(raw_state.get("items") or state.get("deliveries") or [])
    raw_items.extend(_mapping(item) for item in extra_deliveries)
    by_id = {str(item.get("delivery_id") or ""): item for item in raw_items if isinstance(item, Mapping)}
    claims_withdrawn = any(item["lifecycle_state"] == "withdrawn" for item in claims)
    items: list[DeliveryItem] = []
    for requirement in contract.delivery_requirements:
        raw = _mapping(by_id.get(requirement.delivery_id))
        path = f"$.delivery_state.items[{requirement.delivery_id}]"
        artifacts: list[ArtifactRef] = []
        for index, value in enumerate(raw.get("artifact_refs") or []):
            try:
                artifacts.append(ArtifactRef.model_validate(value))
            except ValueError:
                losses.add("delivery_artifact_invalid", f"{path}.artifact_refs[{index}]", "quarantined")
        validation_raw = _mapping(raw.get("validation"))
        checked_at = _optional_instant(validation_raw.get("checked_at"), losses, path + ".validation.checked_at")
        checks = {
            name: bool(validation_raw.get(name, False))
            for name in ("exists", "schema_valid", "content_valid", "references_valid", "bilingual_valid")
        }
        errors = tuple(str(value) for value in validation_raw.get("error_codes", ["not_checked"]) or [])
        validation = DeliveryValidation(
            **checks,
            checked_at=checked_at,
            error_codes=errors,
        )
        status = str(raw.get("status") or "pending")
        complete_validation = artifacts and all(checks.values()) and checked_at is not None and not errors
        if status == "delivered" and not complete_validation:
            status = "validating" if artifacts else "pending"
            losses.add("delivery_validation_incomplete", path, "summary_only")
        elif artifacts and status != "delivered":
            status = "validating"
        elif status == "delivered":
            status = "delivered"
        elif status not in {"pending", "queued", "building", "missing", "failed", "cancelled", "superseded"}:
            status = "pending"
        requested = tuple(str(value) for value in raw.get("requested_claim_ids", []) or [])
        if (
            claims_withdrawn
            or requirement.delivery_id in withdrawn
            or any(artifact.artifact_id in withdrawn for artifact in artifacts)
            or any(value in withdrawn for value in requested)
        ):
            if status != "pending":
                status = "superseded"
        missing_reason = raw.get("missing_reason")
        if status in {"missing", "failed"} and missing_reason is None:
            missing_reason = _reason(
                "legacy_delivery_unavailable",
                "旧交付物不可用或未完成校验。",
                "The legacy delivery is unavailable or has not passed validation.",
            )
        created = _instant(raw.get("created_at"), as_of, losses, path + ".created_at")
        updated = _instant(raw.get("updated_at"), created, losses, path + ".updated_at")
        items.append(
            DeliveryItem(
                delivery_id=requirement.delivery_id,
                kind=requirement.kind,
                requirement=requirement.requirement,
                title=requirement.title,
                status=status,
                requested_claim_ids=requested,
                artifact_refs=tuple(artifacts),
                validation=validation,
                missing_reason=missing_reason,
                alternatives=tuple(raw.get("alternatives") or []),
                created_at=created,
                updated_at=updated,
            )
        )
    if items and all(item.status == "cancelled" for item in items):
        collection_status = "cancelled"
    elif items and all(
        item.status == "delivered"
        if item.requirement == "required"
        else item.status
        in {
            "delivered",
            "missing",
            "failed",
            "cancelled",
            "superseded",
        }
        for item in items
    ):
        collection_status = "complete"
    elif any(item.status != "pending" for item in items):
        collection_status = "partial"
    else:
        collection_status = "pending"
    return DeliveryState(
        delivery_state_id=_identifier("ds_legacy_", contract.investigation_id, [item.delivery_id for item in items]),
        investigation_id=contract.investigation_id,
        revision=1,
        as_of=as_of,
        contract_revision=contract.revision,
        items=tuple(items),
        status=collection_status,
    )


def _negative_memories(
    values: Iterable[Any],
    *,
    default_source: str,
    current: Mapping[str, Fingerprint],
    withdrawn: set[str],
    losses: _Losses,
) -> tuple[list[EvidenceUnitRef], list[dict[str, Any]]]:
    refs: list[EvidenceUnitRef] = []
    review: list[dict[str, Any]] = []
    for index, value in enumerate(values):
        raw = _mapping(value)
        path = f"$.negative_memories[{index}]"
        record_id = str(raw.get("record_id") or raw.get("finding_id") or raw.get("case_id") or "")
        unit_id = str(raw.get("unit_id") or (record_id if record_id.startswith("eu_") else ""))
        if not unit_id:
            unit_id = _identifier("eu_legacy_", record_id or path, raw)
            losses.add("negative_memory_unit_id_unavailable", path, "surrogate_unverified")
        status = str(raw.get("approval_status") or raw.get("status") or "pending_review")
        if status == "disabled":
            status = "rejected"
        if status not in {"pending_review", "approved", "rejected"}:
            status = "pending_review"
            losses.add("negative_memory_approval_unknown", path + ".status", "pending_review_only")
        is_withdrawn = (
            bool(raw.get("withdrawn", False))
            or unit_id in withdrawn
            or record_id in withdrawn
            or f"negative:{record_id}" in withdrawn
        )
        scope = raw.get("scope") if isinstance(raw.get("scope"), Mapping) else {}
        source_id = str(raw.get("source_id") or scope.get("video_id") or default_source)
        provenance = raw.get("provenance") if isinstance(raw.get("provenance"), Mapping) else {}
        required = ("run_id", "investigation_id", "evidence_ids", "version")
        provenance_ok = all(provenance.get(key) for key in required)
        if not provenance_ok:
            losses.add("negative_memory_provenance_unavailable", path + ".provenance", "quarantined")
        acceptance = str(raw.get("acceptance_policy_ref") or "")
        if not acceptance:
            losses.add("negative_memory_acceptance_policy_unavailable", path, "quarantined")
        previous = _fingerprint(raw.get("fingerprint"), source_id)
        current_fp = current.get(source_id)
        matches = current_fp is not None and _same_fp(previous, current_fp)
        if not matches:
            losses.add("negative_memory_fingerprint_mismatch", path + ".fingerprint", "local_invalidation")
        lookup = (
            "match"
            if status == "approved" and not is_withdrawn and provenance_ok and acceptance and matches
            else "stale"
        )
        if status == "approved" and not is_withdrawn and acceptance and provenance_ok:
            refs.append(
                EvidenceUnitRef(
                    unit_id=unit_id,
                    lookup_status=lookup,
                    reason=None if lookup == "match" else "legacy_negative_memory_not_reusable",
                    acceptance_policy_ref=acceptance,
                )
            )
        review.append(
            {
                "unit_id": unit_id,
                "source_record_id": record_id or None,
                "source_id": source_id,
                "approval_status": status,
                "withdrawn": is_withdrawn,
                "acceptance_policy_ref": acceptance or None,
                "provenance_status": "known" if provenance_ok else "unknown",
                "lookup_status": lookup,
                "fingerprint": previous.model_dump(mode="json"),
                "provenance": _plain(provenance),
                "scope": _plain(scope),
                "content": _plain(raw.get("content") or {}),
                "coverage": _plain(raw.get("coverage") or {}),
            }
        )
    refs.sort(key=lambda item: item.unit_id)
    review.sort(key=lambda item: item["unit_id"])
    return refs, review


def _unknown_fingerprint_items(value: Fingerprint) -> set[str]:
    """043 reuse gate: readiness/unknown values are not real generations."""

    unknown_text = {"", "unknown", "null", "none", "unverified", "unknown_content", "0"}
    unknown: set[str] = set()
    for item in _FINGERPRINT_ITEMS:
        current = getattr(value, item)
        if item == "tool_versions":
            if not current or any(str(version).strip().lower() in unknown_text for version in current.values()):
                unknown.add(item)
        elif item == "index_version":
            generation = str(current).strip().lower()
            if generation in (unknown_text - {"none"}) | {"ready", "missing"}:
                unknown.add(item)
        elif item == "content_hash":
            text = str(current).strip()
            if len(text) < 8 or text.lower() in unknown_text:
                unknown.add(item)
        elif not str(current).strip() or str(current).strip().lower() in unknown_text:
            unknown.add(item)
    return unknown


def _invalidations(
    previous: Mapping[str, Fingerprint],
    current: Mapping[str, Fingerprint],
    *,
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]],
    claim_sources: Mapping[str, str],
    claim_records: Iterable[Mapping[str, Any]],
    entity_sources: Mapping[str, str],
    tracklet_sources: Mapping[str, str],
    instance_sources: Mapping[str, str],
    hypothesis_sources: Mapping[str, str],
    delivery_state: DeliveryState,
    evidence_refs: Iterable[EvidenceUnitRef],
    as_of: datetime,
    losses: _Losses,
    hypothesis_records: Iterable[Mapping[str, Any]] = (),
    reject_unknown: bool = True,
) -> list[Invalidation]:
    claim_records = tuple(_mapping(item) for item in claim_records)
    hypothesis_records = tuple(_mapping(item) for item in hypothesis_records)
    by_source_refs: dict[str, dict[str, set[str]]] = {}
    for source_id in previous:
        by_source_refs[source_id] = {name: set() for name in _FINGERPRINT_ITEMS}
        source_coverage = coverage_sources.get(source_id, {})
        all_coverage = set(source_coverage)
        by_source_refs[source_id]["content_hash"].update(all_coverage)
        by_source_refs[source_id]["timebase_version"].update(all_coverage)
        by_source_refs[source_id]["index_version"].update(
            cid for cid, meta in source_coverage.items() if meta["lane"] == "indexed"
        )
        by_source_refs[source_id]["criteria_version"].update(
            cid for cid, meta in source_coverage.items() if meta["lane"] == "measured"
        )
        by_source_refs[source_id]["model_profile_id"].update(
            cid
            for cid, meta in source_coverage.items()
            if meta["lane"] in {"inspected", "sampled"} or meta.get("model_profile_id")
        )
        by_source_refs[source_id]["prompt_version"].update(
            cid
            for cid, meta in source_coverage.items()
            if meta["lane"] in {"inspected", "sampled"} or meta.get("prompt_version")
        )
        for cid, meta in source_coverage.items():
            if meta.get("tool"):
                by_source_refs[source_id]["tool_versions"].add(cid)
        source_claims = {cid for cid, source in claim_sources.items() if source == source_id}
        source_entities = {eid for eid, source in entity_sources.items() if source == source_id}
        source_tracklets = {tid for tid, source in tracklet_sources.items() if source == source_id}
        source_instances = {iid for iid, source in instance_sources.items() if source == source_id}
        source_hypotheses = {hid for hid, source in hypothesis_sources.items() if source == source_id}
        for item in ("content_hash", "timebase_version"):
            by_source_refs[source_id][item].update(
                source_claims | source_entities | source_tracklets | source_instances | source_hypotheses
            )
        by_source_refs[source_id]["criteria_version"].update(source_claims | source_instances | source_hypotheses)
        unit_ids = {ref.unit_id for ref in evidence_refs}
        by_source_refs[source_id]["index_version"].update(unit_ids)
        delivery_ids = {item.delivery_id for item in delivery_state.items}
        by_source_refs[source_id]["content_hash"].update(delivery_ids)
        by_source_refs[source_id]["timebase_version"].update(delivery_ids)

    invalidations: list[Invalidation] = []
    for source_id, old in sorted(previous.items()):
        new = current.get(source_id)
        if new is None:
            continue
        unknown_current = _unknown_fingerprint_items(new) if reject_unknown else set()
        for item in _FINGERPRINT_ITEMS:
            old_value = getattr(old, item)
            new_value = getattr(new, item)
            if old_value == new_value and item not in unknown_current:
                continue
            refs = set(by_source_refs[source_id][item])
            if item in {"model_profile_id", "prompt_version", "tool_versions"}:
                if item == "tool_versions" and isinstance(old_value, dict) and isinstance(new_value, dict):
                    changed_tools = {
                        key
                        for key in set(old_value) | set(new_value)
                        if old_value.get(key) != new_value.get(key)
                    }
                    refs = {
                        cid
                        for cid, meta in coverage_sources.get(source_id, {}).items()
                        if meta.get("tool") in changed_tools
                    }
                affected_observations = {
                    observation_id
                    for cid in refs
                    for observation_id in coverage_sources.get(source_id, {})
                    .get(cid, {})
                    .get("observation_ids", [])
                }
                # Model/prompt/tool changes invalidate the claims and hypotheses
                # grounded in the affected observations, not every claim from the
                # source.  Missing evidence provenance remains fail-closed.
                refs.update(
                    str(claim["claim_id"])
                    for claim in claim_records
                    if claim_sources.get(str(claim["claim_id"])) == source_id
                    and (
                        not claim.get("evidence_ids")
                        or affected_observations.intersection(claim.get("evidence_ids", []))
                    )
                )
                refs.update(
                    str(hypothesis["hypothesis_id"])
                    for hypothesis in hypothesis_records
                    if hypothesis_sources.get(str(hypothesis["hypothesis_id"])) == source_id
                    and affected_observations.intersection(
                        tuple(hypothesis.get("support_evidence_ids", ()))
                        + tuple(hypothesis.get("counter_evidence_ids", ()))
                    )
                )
            if not refs:
                losses.add(
                    "fingerprint_dependency_unavailable",
                    f"$.fingerprints.{source_id}.{item}",
                    "local_invalidation",
                )
                continue
            invalidations.append(
                Invalidation(
                    code=f"fingerprint_{item}_mismatch",
                    fingerprint_item=item,
                    affected_refs=tuple(sorted(refs)),
                    reason=LocalizedText(
                        zh=f"来源 {source_id} 的 {item} 已变化；仅相关旧引用失效。",
                        en=f"The {item} for source {source_id} changed; only dependent legacy references are invalidated.",
                    ),
                    as_of=as_of,
                )
            )
    return invalidations


def _withdrawal_invalidations(
    withdrawn: set[str],
    *,
    claims: Iterable[Mapping[str, Any]],
    entity_graph: EntityGraph,
    hypothesis_set: HypothesisSet,
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]],
    delivery_state: DeliveryState,
    evidence_refs: Iterable[EvidenceUnitRef],
    as_of: datetime,
) -> list[Invalidation]:
    if not withdrawn:
        return []
    affected: set[str] = set()
    for claim in claims:
        if claim["lifecycle_state"] == "withdrawn" or withdrawn.intersection(claim["evidence_ids"]):
            affected.add(claim["claim_id"])
    for entity in entity_graph.entities:
        if entity.entity_id in withdrawn or withdrawn.intersection(entity.evidence_ids):
            affected.add(entity.entity_id)
            affected.update(entity.tracklet_ids)
    for tracklet in entity_graph.tracklets:
        if tracklet.tracklet_id in withdrawn or withdrawn.intersection(tracklet.observation_ids):
            affected.add(tracklet.tracklet_id)
    for instance in entity_graph.instances:
        if instance["instance_id"] in withdrawn or withdrawn.intersection(instance["evidence_ids"]):
            affected.add(instance["instance_id"])
    for hypothesis in hypothesis_set.hypotheses:
        if hypothesis.hypothesis_id in withdrawn or withdrawn.intersection(
            hypothesis.support_evidence_ids + hypothesis.counter_evidence_ids
        ):
            affected.add(hypothesis.hypothesis_id)
    for source in coverage_sources.values():
        for coverage_id, metadata in source.items():
            if coverage_id in withdrawn or withdrawn.intersection(metadata["observation_ids"]):
                affected.add(coverage_id)
    for item in delivery_state.items:
        if item.delivery_id in withdrawn or any(ref.artifact_id in withdrawn for ref in item.artifact_refs):
            affected.add(item.delivery_id)
    for ref in evidence_refs:
        if ref.unit_id in withdrawn:
            affected.add(ref.unit_id)
    if not affected:
        return []
    return [
        Invalidation(
            code="legacy_record_withdrawn",
            fingerprint_item="withdrawal",
            affected_refs=tuple(sorted(affected)),
            reason=LocalizedText(
                zh="旧记录或其证据已撤回；相关引用不得进入行为上下文。",
                en="A legacy record or its evidence was withdrawn; dependent references are excluded from behavior context.",
            ),
            as_of=as_of,
        )
    ]


def _reopen_invalidated_questions(
    graph: QuestionGraph,
    invalidations: Iterable[Invalidation],
    *,
    claims: Iterable[Mapping[str, Any]],
    entity_graph: EntityGraph,
    hypothesis_set: HypothesisSet,
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> QuestionGraph:
    """Propagate local invalidation to dependent terminal questions, not the whole graph."""

    refs = {ref for item in invalidations for ref in item.affected_refs}
    if not refs:
        return graph
    invalid_evidence = set(refs)
    for claim in claims:
        if claim["claim_id"] in refs or refs.intersection(claim["evidence_ids"]):
            invalid_evidence.update(claim["evidence_ids"])
    for entity in entity_graph.entities:
        if entity.entity_id in refs or refs.intersection(entity.evidence_ids):
            invalid_evidence.update(entity.evidence_ids)
    for tracklet in entity_graph.tracklets:
        if tracklet.tracklet_id in refs or refs.intersection(tracklet.observation_ids):
            invalid_evidence.update(tracklet.observation_ids)
    for instance in entity_graph.instances:
        if instance["instance_id"] in refs or refs.intersection(instance["evidence_ids"]):
            invalid_evidence.update(instance["evidence_ids"])
    for hypothesis in hypothesis_set.hypotheses:
        evidence = hypothesis.support_evidence_ids + hypothesis.counter_evidence_ids
        if hypothesis.hypothesis_id in refs or refs.intersection(evidence):
            invalid_evidence.update(evidence)
    for source in coverage_sources.values():
        for coverage_id, metadata in source.items():
            if coverage_id in refs:
                invalid_evidence.update(metadata["observation_ids"])
    questions = []
    for node in graph.questions:
        if node.status in node.allowed_terminal_states and invalid_evidence.intersection(node.evidence_ids):
            node = node.model_copy(
                update={
                    "status": "investigating",
                    "status_reason": _reason(
                        "evidence_invalidated",
                        "相关旧证据因指纹变化或撤回而失效，重新调查。",
                        "Dependent legacy evidence was invalidated by a fingerprint change or withdrawal; investigation is reopened.",
                        *sorted(invalid_evidence.intersection(node.evidence_ids)),
                    ),
                    "reopened_from_question_id": node.question_id,
                }
            )
        questions.append(node)
    return graph.model_copy(update={"questions": tuple(questions), "status": "open"})


@dataclass(frozen=True)
class LegacyMigrationResult:
    """One deterministic migration result; metadata is outside WorkingSet's strict schema."""

    working_set: WorkingSet
    claims: tuple[dict[str, Any], ...]
    negative_memory_review: tuple[dict[str, Any], ...]
    coverage_sources: dict[str, dict[str, dict[str, Any]]]
    legacy: dict[str, Any]
    origin: dict[str, Any]
    losses: tuple[dict[str, str], ...]
    trace_summary: dict[str, int]
    _withdrawn_refs: tuple[str, ...] = field(default=(), repr=False)
    _dependency_sources: dict[str, dict[str, str]] = field(default_factory=dict, repr=False)

    @property
    def loss_codes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item["code"] for item in self.losses))

    def behavior_context(self, *, withdrawn_refs: Iterable[Any] = ()) -> dict[str, Any]:
        return project_behavior_context(self, withdrawn_refs=withdrawn_refs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "working_set": self.working_set.model_dump(mode="json"),
            "claims": _plain(self.claims),
            "negative_memory_review": _plain(self.negative_memory_review),
            "coverage_sources": _plain(self.coverage_sources),
            "legacy": _plain(self.legacy),
            "origin": _plain(self.origin),
            "losses": _plain(self.losses),
            "trace_summary": dict(self.trace_summary),
        }


def project_behavior_context(
    migration: LegacyMigrationResult,
    *,
    withdrawn_refs: Iterable[Any] = (),
) -> dict[str, Any]:
    """Apply one read gate to every behavior-facing legacy projection.

    Invalidated spans are omitted rather than reclassified as successful coverage;
    unknown/never-observed complement segments remain.  Budget and delivery facts
    remain available for audit and recovery even when their evidence is invalidated.
    """
    extra = (
        {
            str(item.get("id") or item.get("record_id") or "") if isinstance(item, Mapping) else str(item)
            for item in withdrawn_refs
        }
        if not isinstance(withdrawn_refs, (str, bytes))
        else {withdrawn_refs}
    )
    extra.discard("")
    withdrawn = set(migration._withdrawn_refs) | extra
    invalidated = {ref for item in migration.working_set.invalidations for ref in item.affected_refs} | withdrawn
    claims = [
        copy.deepcopy(claim)
        for claim in migration.claims
        if claim["claim_id"] not in invalidated and claim["lifecycle_state"] != "withdrawn"
    ]
    graph = migration.working_set.entity_graph
    entities = [
        item.model_dump(mode="json")
        for item in graph.entities
        if item.entity_id not in invalidated and not invalidated.intersection(item.evidence_ids)
    ]
    entity_ids = {item["entity_id"] for item in entities}
    tracklets = [
        item.model_dump(mode="json")
        for item in graph.tracklets
        if item.tracklet_id not in invalidated
        and item.entity_id in entity_ids
        and not invalidated.intersection(item.observation_ids)
        and item.status != "withdrawn"
    ]
    timelines = [
        item.model_dump(mode="json")
        for item in graph.timelines
        if item.entity_id in entity_ids and not invalidated.intersection(item.evidence_ids)
    ]
    instances = [
        copy.deepcopy(item)
        for item in graph.instances
        if item["instance_id"] not in invalidated and not invalidated.intersection(item["evidence_ids"])
    ]
    hypotheses = [
        item.model_dump(mode="json")
        for item in migration.working_set.hypothesis_set.hypotheses
        if item.hypothesis_id not in invalidated
        and item.status != "withdrawn"
        and not invalidated.intersection(item.support_evidence_ids + item.counter_evidence_ids)
    ]
    coverage = copy.deepcopy(migration.working_set.coverage_cube)
    removed_coverage: set[str] = set()
    for lane, segments in coverage["partitions"].items():
        kept = []
        for segment in segments:
            ids = set(segment["coverage_ids"])
            observed = {
                obs
                for source in migration.coverage_sources.values()
                for coverage_id in ids
                for obs in source.get(coverage_id, {}).get("observation_ids", [])
            }
            if ids & invalidated or observed & invalidated:
                removed_coverage.update(ids)
                continue
            kept.append(segment)
        coverage["partitions"][lane] = kept
    active_units = [
        item.model_dump(mode="json")
        for item in migration.working_set.evidence_unit_refs
        if item.lookup_status == "match" and item.unit_id not in invalidated
    ]
    active_unit_ids = {item["unit_id"] for item in active_units}
    pending_memory = [
        copy.deepcopy(item) for item in migration.negative_memory_review if item["unit_id"] not in active_unit_ids
    ]
    delivery = migration.working_set.delivery_state.model_dump(mode="json")
    for item in delivery["items"]:
        if item["delivery_id"] in invalidated:
            item["status"] = "superseded"
    delivery_items = delivery["items"]
    if delivery_items and all(item["status"] == "cancelled" for item in delivery_items):
        delivery["status"] = "cancelled"
    elif delivery_items and all(
        item["status"] == "delivered"
        if item["requirement"] == "required"
        else item["status"]
        in {
            "delivered",
            "missing",
            "failed",
            "cancelled",
            "superseded",
        }
        for item in delivery_items
    ):
        delivery["status"] = "complete"
    elif any(item["status"] != "pending" for item in delivery_items):
        delivery["status"] = "partial"
    else:
        delivery["status"] = "pending"
    return {
        "question_graph": migration.working_set.question_graph.model_dump(mode="json"),
        "open_question_ids": [
            node.question_id
            for node in migration.working_set.question_graph.questions
            if node.status not in node.allowed_terminal_states
        ],
        "claims": claims,
        "entities": entities,
        "tracklets": tracklets,
        "timelines": timelines,
        "instances": instances,
        "hypotheses": hypotheses,
        "coverage_cube": coverage,
        "invalidated_coverage_refs": sorted(removed_coverage),
        "budget_ledger": copy.deepcopy(migration.working_set.budget_ledger),
        "delivery_state": delivery,
        "source_joint_state": copy.deepcopy(migration.working_set.source_joint_state),
        "evidence_unit_refs": active_units,
        "pending_negative_memory": pending_memory,
        "invalidations": [item.model_dump(mode="json") for item in migration.working_set.invalidations],
        "losses": _plain(migration.losses),
    }


def migrate_legacy_working_set(
    *,
    task_contract: TaskContract,
    investigation_state: InvestigationState | Mapping[str, Any] | None = None,
    react_coverage: Any = None,
    session_slots: Slots | Mapping[str, Any] | None = None,
    trace_cursor: TraceRef | Mapping[str, Any] | None = None,
    legacy_run_events: Iterable[Mapping[str, Any]] = (),
    legacy_claims: Iterable[Mapping[str, Any]] = (),
    legacy_deliveries: Iterable[Mapping[str, Any]] = (),
    negative_memories: Iterable[Any] = (),
    current_fingerprints: Mapping[str, Any] | Any = None,
    withdrawn_refs: Iterable[Any] = (),
    as_of: datetime | str | None = None,
) -> LegacyMigrationResult:
    """Migrate all usable legacy facts into a loss-aware WorkingSet projection.

    ``trace_cursor`` is required unless ``legacy_run_events`` is supplied.  The
    latter are projected by 041 and must contain a planned event.  ``as_of`` is
    explicit for deterministic replay; otherwise the contract timestamp is used
    and an approximation loss is emitted.  No wall clock, UUID or database write
    is used anywhere in this function.
    """
    if not isinstance(task_contract, TaskContract):
        raise LegacyMigrationError("task_contract_required")
    legacy_event_values = list(legacy_run_events)
    legacy_claim_values = list(legacy_claims)
    legacy_delivery_values = list(legacy_deliveries)
    negative_memory_values = list(negative_memories)
    withdrawn_values = [withdrawn_refs] if isinstance(withdrawn_refs, (str, bytes)) else list(withdrawn_refs)
    state = _mapping(investigation_state)
    if state and str(state.get("investigation_id") or "") != task_contract.investigation_id:
        raise LegacyMigrationError("investigation_mismatch")
    scope = state.get("scope") if isinstance(state.get("scope"), Mapping) else {}
    source_id = str(scope.get("video_id") or task_contract.scope.source_ids[0])
    if source_id not in task_contract.scope.source_ids:
        raise LegacyMigrationError("source_scope_mismatch")
    losses = _Losses()
    slots = _slots_payload(session_slots)
    cursor, trace_summary, trace_events, from_legacy_events = _trace_projection(
        legacy_event_values,
        tenant_id=task_contract.tenant_id,
        user_id=task_contract.user_id,
        supplied_cursor=trace_cursor,
        losses=losses,
    )
    if as_of is None:
        resolved_as_of = task_contract.as_of.astimezone(UTC)
        losses.add("snapshot_time_approximated", "$.as_of", "original_preserved")
    else:
        resolved_as_of = _instant(as_of, task_contract.as_of.astimezone(UTC), losses, "$.as_of")
    withdrawn = {
        str(item.get("id") or item.get("record_id") or "") if isinstance(item, Mapping) else str(item)
        for item in withdrawn_values
    }
    withdrawn.discard("")
    source_revision = state.get("state_version")
    if not isinstance(source_revision, int) or isinstance(source_revision, bool) or source_revision < 1:
        source_revision = None
        if state:
            losses.add("source_revision_unavailable", "$.state_version")

    findings = list(state.get("findings") or [])
    findings.extend(legacy_claim_values)
    claims, claim_sources = _claim_projections(
        findings,
        source_id=source_id,
        source_label="investigation_state.findings" if state else "legacy_claims",
        withdrawn=withdrawn,
        losses=losses,
    )
    question_graph, question_ids = _question_graph(
        task_contract,
        state,
        slots,
        claims,
        as_of=resolved_as_of,
        losses=losses,
    )
    legacy: dict[str, Any] = {
        "source_revision": source_revision,
        "slots": slots,
        "budget": _plain(state.get("budget") or {}),
        "observation_ids": [
            str(item.get("observation_id"))
            for item in state.get("observations") or []
            if isinstance(item, Mapping) and item.get("observation_id")
        ],
        "execution": {
            "high_fidelity_recovery": False,
            "legacy_trace_projected": from_legacy_events,
            "working_set_revision": None,
        },
    }
    if state.get("observations"):
        losses.add("typed_observation_projection_unavailable", "$.observations", "summary_only")
    entity_graph, entity_sources, tracklet_sources, instance_sources = _entity_graph(
        task_contract,
        state,
        source_id=source_id,
        as_of=resolved_as_of,
        withdrawn=withdrawn,
        losses=losses,
        legacy=legacy,
    )
    hypothesis_set, hypothesis_sources = _hypothesis_set(
        task_contract,
        state,
        source_id=source_id,
        question_ids=question_ids,
        as_of=resolved_as_of,
        withdrawn=withdrawn,
        losses=losses,
    )
    coverage_by_source: dict[str, dict[str, Any]] = {}
    coverage_sources: dict[str, dict[str, dict[str, Any]]] = {}
    combined_partitions: dict[str, list[dict[str, Any]]] = {name: [] for name in _PARTITIONS}
    combined_coverage_ids: list[str] = []
    combined_failed_history: list[dict[str, Any]] = []
    for sid in task_contract.scope.source_ids:
        react_for_source = react_coverage
        if sid != source_id:
            react_for_source = (
                {sid: react_coverage[sid]} if isinstance(react_coverage, Mapping) and sid in react_coverage else None
            )
        source_coverage = _coverage_from_state(state if sid == source_id else {}, react_for_source, sid)
        coverage_by_source[sid] = source_coverage
        source_cube, source_provenance = _coverage_cube(
            task_contract,
            state if sid == source_id else {},
            source_coverage,
            source_id=sid,
            as_of=resolved_as_of,
            losses=losses,
        )
        coverage_sources.update(source_provenance)
        combined_coverage_ids.extend(source_cube["observation_ids"])
        combined_failed_history.extend(source_cube["failed_history"])
        for lane in _PARTITIONS:
            combined_partitions[lane].extend(source_cube["partitions"][lane])
    for lane in _PARTITIONS:
        combined_partitions[lane].sort(key=lambda item: (item["t_start"], item["t_end"], item["coverage_ids"]))
    combined_coverage_ids = sorted(set(combined_coverage_ids))
    coverage_cube = {
        "coverage_cube_id": _identifier("cc_legacy_", task_contract.investigation_id, combined_coverage_ids),
        "investigation_id": task_contract.investigation_id,
        "revision": 1,
        "as_of": resolved_as_of.isoformat(),
        "observation_ids": combined_coverage_ids,
        "partitions": combined_partitions,
        "failed_history": combined_failed_history,
        "negative_assessments": [],
    }
    budget = _budget_ledger(task_contract, state, trace_events, as_of=resolved_as_of, losses=losses)
    delivery = _delivery_state(
        task_contract,
        state,
        legacy_delivery_values,
        claims,
        withdrawn,
        as_of=resolved_as_of,
        losses=losses,
    )

    previous_fingerprints: dict[str, Fingerprint] = {}
    raw_fingerprints = state.get("fingerprints")
    if source_id:
        raw_fp = state.get("fingerprint")
        if isinstance(raw_fingerprints, Mapping) and source_id in raw_fingerprints:
            raw_fp = raw_fingerprints[source_id]
        previous_fingerprints[source_id] = _fingerprint(raw_fp, source_id)
        if not raw_fp:
            losses.add("fingerprint_incomplete", "$.fingerprint")
    for sid in task_contract.scope.source_ids:
        previous_fingerprints.setdefault(sid, _fingerprint(None, sid))
    resolved_current: dict[str, Fingerprint] = {}
    current_input = current_fingerprints
    if current_input is not None:
        if not isinstance(current_input, Mapping):
            current_input = {source_id: current_input}
        elif any(key in current_input for key in ("content_hash", "content_sha256", "source_id")):
            current_input = {source_id: current_input}
        for sid in task_contract.scope.source_ids:
            if isinstance(current_input, Mapping) and sid in current_input:
                resolved_current[sid] = _fingerprint(current_input[sid], sid)
    evidence_refs, memory_review = _negative_memories(
        negative_memory_values,
        default_source=source_id,
        current=resolved_current,
        withdrawn=withdrawn,
        losses=losses,
    )
    invalidations = _invalidations(
        previous_fingerprints,
        resolved_current,
        coverage_sources=coverage_sources,
        claim_sources=claim_sources,
        claim_records=claims,
        entity_sources=entity_sources,
        tracklet_sources=tracklet_sources,
        instance_sources=instance_sources,
        hypothesis_sources=hypothesis_sources,
        delivery_state=delivery,
        evidence_refs=evidence_refs,
        as_of=resolved_as_of,
        losses=losses,
        hypothesis_records=hypothesis_set.hypotheses,
    )
    invalidations.extend(
        _withdrawal_invalidations(
            withdrawn,
            claims=claims,
            entity_graph=entity_graph,
            hypothesis_set=hypothesis_set,
            coverage_sources=coverage_sources,
            delivery_state=delivery,
            evidence_refs=evidence_refs,
            as_of=resolved_as_of,
        )
    )
    invalidations.sort(key=lambda item: (item.fingerprint_item, item.code, item.affected_refs))
    question_graph = _reopen_invalidated_questions(
        question_graph,
        invalidations,
        claims=claims,
        entity_graph=entity_graph,
        hypothesis_set=hypothesis_set,
        coverage_sources=coverage_sources,
    )
    if any(item.fingerprint_item == "withdrawal" for item in invalidations):
        if entity_graph.entities and all(tracklet.status == "withdrawn" for tracklet in entity_graph.tracklets):
            entity_graph = entity_graph.model_copy(update={"status": "withdrawn"})
        else:
            entity_graph = entity_graph.model_copy(update={"status": "stale"})

    head_claims = tuple(
        claim["claim_id"]
        for claim in claims
        if claim["lifecycle_state"] != "withdrawn"
        and claim["claim_id"] not in {old_id for claim in claims for old_id in claim["supersedes"]}
    )
    source_status = str(state.get("status") or "created")
    joint_status = {
        "answered": "completed",
        "failed": "failed",
        "terminated": "failed",
        "cancelled": "cancelled",
        "running": "running",
        "awaiting_extension": "running",
        "verifying": "running",
    }.get(source_status, "pending")
    joint_sources = []
    for sid in task_contract.scope.source_ids:
        failed_ranges = []
        contract_window = task_contract.scope.windows[0]
        for span in coverage_by_source[sid].get("failed") or []:
            failed_ranges.append(
                {
                    "t_start": float(span.get("t_start") or 0),
                    "t_end": float(span.get("t_end") or 0),
                    "timebase_id": contract_window.timebase_id,
                    "timebase_version": contract_window.timebase_version,
                }
            )
        joint_sources.append(
            {
                "source_id": sid,
                "child_investigation_id": None,
                "status": joint_status if sid == source_id else "pending",
                "clock_offset_s": None,
                "clock_uncertainty_s": None,
                "topology_ref": None,
                "evidence_ids": [],
                "failed_ranges": failed_ranges,
            }
        )
    input_kinds = [
        name
        for name, present in (
            ("investigation_state", bool(state)),
            ("react_coverage", react_coverage is not None),
            ("session_slots", bool(slots)),
            ("legacy_run_events", from_legacy_events),
        )
        if present
    ]
    origin = {
        "kind": "legacy_migration",
        "source": "+".join(input_kinds) or "unknown",
        "source_id": str(state.get("investigation_id") or cursor.run_id),
        "source_schema_version": state.get("schema_version"),
        "source_revision": source_revision,
        "provenance_status": "partial" if losses.tuple() else "available",
        "migration_id": _MIGRATION_ID,
        "projection_id": _identifier(
            "mig_",
            task_contract,
            cursor,
            state,
            slots,
            react_coverage,
            legacy_event_values,
            legacy_claim_values,
            legacy_delivery_values,
            negative_memory_values,
            resolved_current,
            sorted(withdrawn),
            resolved_as_of,
        ),
        "snapshot_revision": 1,
        "snapshot_revision_basis": "new_projection_not_legacy_revision",
        "trace_cursor_status": "read_only_reference",
    }
    working_set = WorkingSet(
        working_set_id=_identifier("wrk_legacy_", task_contract.investigation_id, origin["projection_id"]),
        investigation_id=task_contract.investigation_id,
        tenant_id=task_contract.tenant_id,
        user_id=task_contract.user_id,
        revision=1,
        parent_revision=0,
        as_of=resolved_as_of,
        created_at=resolved_as_of,
        trace_cursor=cursor,
        task_contract_ref=TaskContractRef(
            task_contract_id=task_contract.task_contract_id,
            revision=task_contract.revision,
        ),
        question_graph=question_graph,
        entity_graph=entity_graph,
        hypothesis_set=hypothesis_set,
        evidence_graph_ref=EvidenceGraphRef(
            graph_id=_identifier("evg_legacy_", task_contract.investigation_id, head_claims),
            revision=1,
            head_claim_ids=head_claims,
        ),
        coverage_cube=coverage_cube,
        budget_ledger=budget,
        delivery_state=delivery,
        source_joint_state={
            "sources": joint_sources,
            "selection_reason": None,
            "conflict_ids": [],
        },
        evidence_unit_refs=tuple(evidence_refs),
        fingerprints=tuple(previous_fingerprints[sid] for sid in sorted(previous_fingerprints)),
        invalidations=tuple(invalidations),
        compression=Compression(),
        status="current",
    )
    return LegacyMigrationResult(
        working_set=working_set,
        claims=tuple(claims),
        negative_memory_review=tuple(memory_review),
        coverage_sources=coverage_sources,
        legacy=legacy,
        origin=origin,
        losses=losses.tuple(),
        trace_summary=trace_summary,
        _withdrawn_refs=tuple(sorted(withdrawn)),
        _dependency_sources={
            "claims": dict(claim_sources),
            "entities": dict(entity_sources),
            "tracklets": dict(tracklet_sources),
            "instances": dict(instance_sources),
            "hypotheses": dict(hypothesis_sources),
        },
    )


# ---------------------------------------------------------------------------
# 043 T093: native WorkingSet inheritance / revalidation
# ---------------------------------------------------------------------------


def _resume_cost_unknown() -> dict[str, Any]:
    """Recovery itself is unmetered; unknown dimensions are never filled with zero."""

    return {
        "status": "unknown",
        "usage": {dimension: None for dimension in DIMENSIONS},
        "unknown_dimensions": list(DIMENSIONS),
        "cost_status": "restore_cost_unknown_no_new_media_or_model",
    }


def _inheritance_fingerprints(
    snapshot: WorkingSet,
    current: Mapping[str, Any] | Any,
) -> dict[str, Fingerprint]:
    previous = {item.source_id: item for item in snapshot.fingerprints}
    if current is None:
        # Exact snapshot restoration is deliberately different from starting a new
        # turn against a new runtime generation.  The latter supplies all seven
        # current items and takes the revalidation path below.
        return dict(previous)
    supplied = current
    if not isinstance(supplied, Mapping) or any(
        key in supplied for key in ("content_hash", "content_sha256", "source_id")
    ):
        if len(previous) != 1:
            raise LegacyMigrationError("current_fingerprint_source_required")
        supplied = {next(iter(previous)): supplied}
    resolved: dict[str, Fingerprint] = {}
    for source_id in previous:
        raw = supplied.get(source_id) if isinstance(supplied, Mapping) else None
        # A partial multi-source input must not silently inherit the missing source.
        resolved[source_id] = _fingerprint(raw, source_id)
    return resolved


def _derived_coverage_sources(snapshot: WorkingSet) -> dict[str, dict[str, dict[str, Any]]]:
    """Recover local coverage dependencies from a native snapshot when available."""

    result: dict[str, dict[str, dict[str, Any]]] = {
        item.source_id: {} for item in snapshot.fingerprints
    }
    cube = snapshot.coverage_cube
    records = cube.get("records") or ()
    for raw in records:
        if not isinstance(raw, Mapping):
            continue
        source_id = str(raw.get("source_id") or "")
        coverage_id = str(raw.get("coverage_id") or "")
        if source_id not in result or not coverage_id:
            continue
        method = raw.get("method") if isinstance(raw.get("method"), Mapping) else {}
        result[source_id][coverage_id] = {
            "source_id": source_id,
            "lane": str(raw.get("partition") or "unknown"),
            "observation_ids": [str(value) for value in raw.get("observation_ids") or ()],
            "tool": str(
                method.get("capability_id")
                or method.get("tool")
                or raw.get("tool_invocation_id")
                or ""
            ),
            "model_profile_id": raw.get("model_profile_id"),
            "prompt_version": raw.get("prompt_version"),
            "criteria_version": method.get("version") or method.get("criteria_version"),
            "source_frame_verified": bool(raw.get("source_frame_verified", False)),
            "t_start": float((raw.get("window") or {}).get("t_start") or 0.0),
            "t_end": float((raw.get("window") or {}).get("t_end") or 0.0),
            "history": False,
        }
    # Partition-only legacy snapshots retain their declared intervals.  Unknown
    # tool/model provenance stays empty and is never replaced by a guessed value.
    single_source = next(iter(result)) if len(result) == 1 else None
    for lane, segments in (cube.get("partitions") or {}).items():
        for segment in segments or ():
            if not isinstance(segment, Mapping):
                continue
            source_id = str(segment.get("source_id") or single_source or "")
            if source_id not in result:
                continue
            for coverage_id in segment.get("coverage_ids") or ():
                result[source_id].setdefault(str(coverage_id), {
                    "source_id": source_id,
                    "lane": lane,
                    "observation_ids": [
                        str(point.get("observation_id"))
                        for point in segment.get("timestamps") or ()
                        if isinstance(point, Mapping) and point.get("observation_id")
                    ],
                    "tool": "",
                    "model_profile_id": None,
                    "prompt_version": None,
                    "criteria_version": None,
                    "source_frame_verified": False,
                    "t_start": float(segment.get("t_start") or 0.0),
                    "t_end": float(segment.get("t_end") or 0.0),
                    "history": False,
                })
    return result


def _dependency_source_maps(migration: LegacyMigrationResult) -> dict[str, dict[str, str]]:
    maps = {
        name: dict(migration._dependency_sources.get(name) or {})
        for name in ("claims", "entities", "tracklets", "instances", "hypotheses")
    }
    source_ids = [item.source_id for item in migration.working_set.fingerprints]
    default = source_ids[0] if source_ids else ""
    for claim in migration.claims:
        maps["claims"].setdefault(str(claim["claim_id"]), default)
    graph = migration.working_set.entity_graph
    for entity in graph.entities:
        maps["entities"].setdefault(entity.entity_id, entity.video_id or default)
    for tracklet in graph.tracklets:
        maps["tracklets"].setdefault(tracklet.tracklet_id, tracklet.video_id or default)
    for instance in graph.instances:
        actor = str(instance.get("actor_entity_id") or "")
        maps["instances"].setdefault(
            str(instance["instance_id"]), maps["entities"].get(actor, default)
        )
    for hypothesis in migration.working_set.hypothesis_set.hypotheses:
        maps["hypotheses"].setdefault(hypothesis.hypothesis_id, default)
    return maps


def _native_migration(
    snapshot: WorkingSet,
    *,
    slots: Mapping[str, Any],
    claims: Iterable[Mapping[str, Any]],
    negative_memory_review: Iterable[Mapping[str, Any]],
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]] | None,
    base: LegacyMigrationResult | None,
) -> LegacyMigrationResult:
    if base is not None and base.working_set == snapshot:
        return base
    source_claims = tuple(base.claims if base is not None else claims)
    review = tuple(base.negative_memory_review if base is not None else negative_memory_review)
    provenance = (
        copy.deepcopy(base.coverage_sources)
        if base is not None
        else copy.deepcopy(coverage_sources) if coverage_sources is not None
        else _derived_coverage_sources(snapshot)
    )
    legacy = copy.deepcopy(base.legacy) if base is not None else {}
    legacy["slots"] = copy.deepcopy(dict(slots))
    origin = copy.deepcopy(base.origin) if base is not None else {
        "kind": "working_set_snapshot",
        "source": "session_store",
        "source_id": snapshot.working_set_id,
        "source_revision": snapshot.revision,
        "snapshot_revision": snapshot.revision,
        "trace_cursor_status": "read_only_reference",
    }
    return LegacyMigrationResult(
        working_set=snapshot,
        claims=tuple(copy.deepcopy(list(source_claims))),
        negative_memory_review=tuple(copy.deepcopy(list(review))),
        coverage_sources=provenance,
        legacy=legacy,
        origin=origin,
        losses=tuple(base.losses) if base is not None else (),
        trace_summary=dict(base.trace_summary) if base is not None else {
            name: 0 for name in _TRACE_TYPES
        },
        _withdrawn_refs=tuple(base._withdrawn_refs) if base is not None else (),
        _dependency_sources=(
            copy.deepcopy(base._dependency_sources) if base is not None else {}
        ),
    )


def _expanded_invalidations(
    values: Iterable[Invalidation],
    *,
    claims: Iterable[Mapping[str, Any]],
    entity_graph: EntityGraph,
    hypothesis_set: HypothesisSet,
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]],
    delivery_state: DeliveryState,
) -> list[Invalidation]:
    """Propagate each invalidation through dependencies, never across unrelated branches."""

    claim_values = tuple(claims)
    expanded: list[Invalidation] = []
    for invalidation in values:
        refs = set(invalidation.affected_refs)
        while True:
            before = len(refs)
            for source in coverage_sources.values():
                for coverage_id, metadata in source.items():
                    observations = set(metadata.get("observation_ids") or ())
                    if coverage_id in refs or refs.intersection(observations):
                        refs.add(coverage_id)
                        refs.update(observations)
            for claim in claim_values:
                evidence = set(claim.get("evidence_ids") or ())
                if claim["claim_id"] in refs or refs.intersection(evidence):
                    refs.add(str(claim["claim_id"]))
            for entity in entity_graph.entities:
                tracklet_ids = set(entity.tracklet_ids)
                if (
                    entity.entity_id in refs
                    or refs.intersection(entity.evidence_ids)
                    or refs.intersection(tracklet_ids)
                ):
                    refs.add(entity.entity_id)
                    refs.update(tracklet_ids)
            for tracklet in entity_graph.tracklets:
                if tracklet.tracklet_id in refs or refs.intersection(tracklet.observation_ids):
                    refs.add(tracklet.tracklet_id)
            for instance in entity_graph.instances:
                actor = str(instance.get("actor_entity_id") or "")
                if (
                    instance["instance_id"] in refs
                    or actor in refs
                    or refs.intersection(instance.get("evidence_ids") or ())
                ):
                    refs.add(str(instance["instance_id"]))
            for hypothesis in hypothesis_set.hypotheses:
                evidence = set(hypothesis.support_evidence_ids + hypothesis.counter_evidence_ids)
                if hypothesis.hypothesis_id in refs or refs.intersection(evidence):
                    refs.add(hypothesis.hypothesis_id)
            for item in delivery_state.items:
                artifact_ids = {ref.artifact_id for ref in item.artifact_refs}
                if (
                    item.delivery_id in refs
                    or refs.intersection(item.requested_claim_ids)
                    or refs.intersection(artifact_ids)
                ):
                    refs.add(item.delivery_id)
            if len(refs) == before:
                break
        expanded.append(invalidation.model_copy(update={"affected_refs": tuple(sorted(refs))}))
    return expanded


def _delivery_collection_status(items: Iterable[DeliveryItem]) -> str:
    values = tuple(items)
    if values and all(item.status == "cancelled" for item in values):
        return "cancelled"
    if values and all(
        item.status == "delivered"
        if item.requirement == "required"
        else item.status in {"delivered", "missing", "failed", "cancelled", "superseded"}
        for item in values
    ):
        return "complete"
    if any(item.status != "pending" for item in values):
        return "partial"
    return "pending"


def _delivery_after_invalidations(
    delivery: DeliveryState,
    invalidations: Iterable[Invalidation],
    *,
    as_of: datetime,
) -> DeliveryState:
    refs = {ref for item in invalidations for ref in item.affected_refs}
    if not refs:
        return delivery
    items: list[DeliveryItem] = []
    for item in delivery.items:
        artifact_ids = {ref.artifact_id for ref in item.artifact_refs}
        if (
            item.delivery_id in refs
            or refs.intersection(item.requested_claim_ids)
            or refs.intersection(artifact_ids)
        ):
            item = item.model_copy(update={"status": "superseded", "updated_at": as_of})
        items.append(item)
    payload = delivery.model_dump(mode="python")
    payload.update({"items": tuple(items), "status": _delivery_collection_status(items)})
    return DeliveryState.model_validate(payload)


def _withdrawn_domain_projection(
    migration: LegacyMigrationResult,
    withdrawn: set[str],
) -> tuple[list[dict[str, Any]], EntityGraph, HypothesisSet]:
    claims = copy.deepcopy(list(migration.claims))
    for claim in claims:
        if (
            claim.get("deleted_at")
            or claim["claim_id"] in withdrawn
            or f"claim:{claim['claim_id']}" in withdrawn
        ):
            claim["lifecycle_state"] = "withdrawn"
    graph = migration.working_set.entity_graph
    tracklets = tuple(
        item.model_copy(update={"status": "withdrawn"})
        if (
            item.tracklet_id in withdrawn
            or str(item.entity_id or "") in withdrawn
            or withdrawn.intersection(item.observation_ids)
        )
        else item
        for item in graph.tracklets
    )
    if graph.entities and tracklets and all(item.status == "withdrawn" for item in tracklets):
        graph_status = "withdrawn"
    elif withdrawn:
        graph_status = "stale"
    else:
        graph_status = graph.status
    graph = graph.model_copy(update={"tracklets": tracklets, "status": graph_status})
    hypotheses = tuple(
        item.model_copy(update={"status": "withdrawn"})
        if (
            item.hypothesis_id in withdrawn
            or withdrawn.intersection(item.support_evidence_ids + item.counter_evidence_ids)
        )
        else item
        for item in migration.working_set.hypothesis_set.hypotheses
    )
    if hypotheses and all(item.status == "withdrawn" for item in hypotheses):
        hypothesis_status = "withdrawn"
    elif withdrawn:
        hypothesis_status = "stale"
    else:
        hypothesis_status = migration.working_set.hypothesis_set.status
    hypothesis_set = migration.working_set.hypothesis_set.model_copy(
        update={"hypotheses": hypotheses, "status": hypothesis_status}
    )
    return claims, graph, hypothesis_set


def _planning_context(migration: LegacyMigrationResult) -> dict[str, Any]:
    """One behavior read gate: pending/rejected/withdrawn memory is review-only."""

    context = project_behavior_context(migration, withdrawn_refs=migration._withdrawn_refs)
    # T021 keeps pending_negative_memory for migration audit.  T093's planning
    # context deliberately omits it altogether; the review tuple remains available
    # on WorkingSetInheritance, outside every behavior-facing read path.
    context.pop("pending_negative_memory", None)
    return context


@dataclass(frozen=True)
class WorkingSetInheritance:
    """A read-only inherited snapshot plus its safe planning context."""

    migration: LegacyMigrationResult
    context: dict[str, Any]
    slots: dict[str, Any]
    status: str
    changed_items: tuple[str, ...]
    recompute_refs: tuple[str, ...]
    cost: dict[str, Any]
    media_recomputed: bool = False
    model_recomputed: bool = False

    @property
    def working_set(self) -> WorkingSet:
        return self.migration.working_set

    @property
    def negative_memory_review(self) -> tuple[dict[str, Any], ...]:
        return self.migration.negative_memory_review

    @property
    def restored(self) -> bool:
        return self.status == "restored"

    def to_dict(self) -> dict[str, Any]:
        return {
            "working_set": self.working_set.model_dump(mode="json"),
            "context": _plain(self.context),
            "legacy_slots": _plain(self.slots),
            "status": self.status,
            "changed_items": list(self.changed_items),
            "recompute_refs": list(self.recompute_refs),
            "media_recomputed": self.media_recomputed,
            "model_recomputed": self.model_recomputed,
            "cost": _plain(self.cost),
            "review": {
                "negative_memory": _plain(self.negative_memory_review),
                "losses": _plain(self.migration.losses),
            },
        }


def _inheritance_result(
    migration: LegacyMigrationResult,
    *,
    slots: Mapping[str, Any],
    status: str,
    changed_items: Iterable[str],
) -> WorkingSetInheritance:
    recompute_refs = tuple(sorted({
        ref
        for item in migration.working_set.invalidations
        for ref in item.affected_refs
    }))
    return WorkingSetInheritance(
        migration=migration,
        context=_planning_context(migration),
        slots=copy.deepcopy(dict(slots)),
        status=status,
        changed_items=tuple(dict.fromkeys(changed_items)),
        recompute_refs=recompute_refs,
        cost=_resume_cost_unknown(),
        media_recomputed=False,
        model_recomputed=False,
    )


def inherit_working_set(
    previous: LegacyMigrationResult | WorkingSet | Mapping[str, Any],
    *,
    current_fingerprints: Mapping[str, Any] | Any = None,
    session_slots: Slots | Mapping[str, Any] | None = None,
    withdrawn_refs: Iterable[Any] = (),
    as_of: datetime | str | None = None,
    migration: LegacyMigrationResult | None = None,
    claims: Iterable[Mapping[str, Any]] = (),
    negative_memory_review: Iterable[Mapping[str, Any]] = (),
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
) -> WorkingSetInheritance:
    """Inherit a complete WorkingSet and locally revalidate all seven fingerprints.

    No media/model callback, Trace write, revision allocation or budget mutation is
    performed.  A changed projection is marked ``restoring`` and keeps the previous
    fingerprint tuple for audit; the caller explicitly turns it into a later
    committed revision after doing the required reacquisition.  Exact restoration
    returns the original migration/snapshot object and never reruns T021.
    """

    slots = _slots_payload(session_slots)
    if isinstance(previous, LegacyMigrationResult):
        if migration is not None:
            raise LegacyMigrationError("duplicate_migration_projection")
        base = previous
        if not slots:
            slots = copy.deepcopy(base.legacy.get("slots") or {})
    else:
        snapshot = previous if isinstance(previous, WorkingSet) else WorkingSet.model_validate(previous)
        if migration is not None and migration.working_set == snapshot:
            base = migration
        else:
            base = _native_migration(
                snapshot,
                slots=slots,
                claims=claims,
                negative_memory_review=negative_memory_review,
                coverage_sources=coverage_sources,
                base=migration,
            )
        if not slots:
            slots = copy.deepcopy(base.legacy.get("slots") or {})
    snapshot = base.working_set
    previous_fps = {item.source_id: item for item in snapshot.fingerprints}
    resolved_current = _inheritance_fingerprints(snapshot, current_fingerprints)
    changed_items = tuple(dict.fromkeys(
        item
        for source_id in sorted(previous_fps)
        for item in _FINGERPRINT_ITEMS
        if (
            getattr(previous_fps[source_id], item) != getattr(resolved_current[source_id], item)
            or (
                current_fingerprints is not None
                and item in _unknown_fingerprint_items(resolved_current[source_id])
            )
        )
    ))
    extra_withdrawn = [withdrawn_refs] if isinstance(withdrawn_refs, (str, bytes)) else list(withdrawn_refs)
    supplied_withdrawn = {
        str(item.get("id") or item.get("record_id") or "") if isinstance(item, Mapping) else str(item)
        for item in extra_withdrawn
    }
    supplied_withdrawn.discard("")
    new_withdrawn = supplied_withdrawn - set(base._withdrawn_refs)
    if not changed_items and not new_withdrawn:
        # Native same-Session recovery: no T021 migration, reacquisition, new
        # revision, new event, or duplicated historical cost is necessary.
        return _inheritance_result(base, slots=slots, status="restored", changed_items=())

    resolved_as_of = snapshot.as_of if as_of is None else _instant(
        as_of, snapshot.as_of, _Losses(), "$.as_of"
    )
    withdrawn = set(base._withdrawn_refs) | supplied_withdrawn
    losses = _Losses()
    losses.extend(base.losses)
    claim_values, entity_graph, hypothesis_set = _withdrawn_domain_projection(base, withdrawn)
    source_maps = _dependency_source_maps(base)
    memory_refs, memory_review = _negative_memories(
        base.negative_memory_review,
        default_source=next(iter(previous_fps), ""),
        current=resolved_current,
        withdrawn=withdrawn,
        losses=losses,
    )
    memory_ids = {str(item.get("unit_id") or "") for item in base.negative_memory_review}
    evidence_refs = [
        ref for ref in snapshot.evidence_unit_refs if ref.unit_id not in memory_ids
    ]
    known_units = {ref.unit_id for ref in evidence_refs}
    evidence_refs.extend(ref for ref in memory_refs if ref.unit_id not in known_units)
    delivery = _delivery_after_invalidations(
        snapshot.delivery_state,
        [
            item for item in snapshot.invalidations
            if item.fingerprint_item == "withdrawal"
        ],
        as_of=resolved_as_of,
    )
    new_invalidations = _invalidations(
        previous_fps,
        resolved_current,
        coverage_sources=base.coverage_sources,
        claim_sources=source_maps["claims"],
        claim_records=claim_values,
        entity_sources=source_maps["entities"],
        tracklet_sources=source_maps["tracklets"],
        instance_sources=source_maps["instances"],
        hypothesis_sources=source_maps["hypotheses"],
        delivery_state=delivery,
        evidence_refs=evidence_refs,
        as_of=resolved_as_of,
        losses=losses,
        hypothesis_records=hypothesis_set.hypotheses,
        reject_unknown=current_fingerprints is not None,
    )
    new_invalidations.extend(_withdrawal_invalidations(
        new_withdrawn,
        claims=claim_values,
        entity_graph=entity_graph,
        hypothesis_set=hypothesis_set,
        coverage_sources=base.coverage_sources,
        delivery_state=delivery,
        evidence_refs=evidence_refs,
        as_of=resolved_as_of,
    ))
    combined = _expanded_invalidations(
        (*snapshot.invalidations, *new_invalidations),
        claims=claim_values,
        entity_graph=entity_graph,
        hypothesis_set=hypothesis_set,
        coverage_sources=base.coverage_sources,
        delivery_state=delivery,
    )
    unique: dict[tuple[Any, ...], Invalidation] = {}
    for item in combined:
        key = (item.fingerprint_item, item.code, item.affected_refs, item.as_of)
        unique[key] = item
    invalidations = sorted(
        unique.values(),
        key=lambda item: (item.fingerprint_item, item.code, item.affected_refs, item.as_of),
    )
    delivery = _delivery_after_invalidations(delivery, invalidations, as_of=resolved_as_of)
    question_graph = _reopen_invalidated_questions(
        snapshot.question_graph,
        invalidations,
        claims=claim_values,
        entity_graph=entity_graph,
        hypothesis_set=hypothesis_set,
        coverage_sources=base.coverage_sources,
    )
    invalidated_refs = {ref for item in invalidations for ref in item.affected_refs}
    head_claims = tuple(
        claim["claim_id"]
        for claim in claim_values
        if claim["lifecycle_state"] != "withdrawn"
        and claim["claim_id"] not in invalidated_refs
        and claim["claim_id"] not in {
            old_id for claim in claim_values for old_id in claim.get("supersedes", ())
        }
    )
    projection_id = _identifier(
        "inherit_",
        snapshot.working_set_id,
        resolved_current,
        sorted(withdrawn),
        [item.model_dump(mode="json") for item in invalidations],
    )
    payload = snapshot.model_dump(mode="python")
    payload.update({
        "working_set_id": _identifier("wrk_inherit_", projection_id),
        "as_of": resolved_as_of,
        "question_graph": question_graph,
        "entity_graph": entity_graph,
        "hypothesis_set": hypothesis_set,
        "evidence_graph_ref": snapshot.evidence_graph_ref.model_copy(
            update={"head_claim_ids": head_claims}
        ),
        "delivery_state": delivery,
        "evidence_unit_refs": tuple(evidence_refs),
        "invalidations": tuple(invalidations),
        # Revalidation is a read-only projection, not a second current revision.
        "status": "restoring",
    })
    inherited_snapshot = WorkingSet.model_validate(payload)
    legacy = copy.deepcopy(base.legacy)
    legacy["slots"] = copy.deepcopy(slots)
    origin = copy.deepcopy(base.origin)
    origin.update({
        "kind": "working_set_inheritance",
        "parent_projection_id": base.origin.get("projection_id"),
        "projection_id": projection_id,
        "trace_cursor_status": "read_only_reference",
    })
    inherited_migration = LegacyMigrationResult(
        working_set=inherited_snapshot,
        claims=tuple(claim_values),
        negative_memory_review=tuple(memory_review),
        coverage_sources=copy.deepcopy(base.coverage_sources),
        legacy=legacy,
        origin=origin,
        losses=losses.tuple(),
        trace_summary=dict(base.trace_summary),
        _withdrawn_refs=tuple(sorted(withdrawn)),
        _dependency_sources=source_maps,
    )
    return _inheritance_result(
        inherited_migration,
        slots=slots,
        status="partially_invalidated",
        changed_items=changed_items,
    )


# Explicit aliases for callers that name the source rather than the target.
migrate_legacy_session = migrate_legacy_working_set
migrate_legacy_state = migrate_legacy_working_set
migrate_investigation_state = migrate_legacy_working_set
project_legacy_session = migrate_legacy_working_set
project_legacy_working_set = migrate_legacy_working_set


__all__ = [
    "LegacyMigrationError",
    "LegacyMigrationResult",
    "WorkingSetInheritance",
    "inherit_working_set",
    "migrate_investigation_state",
    "migrate_legacy_session",
    "migrate_legacy_state",
    "migrate_legacy_working_set",
    "project_behavior_context",
    "project_legacy_session",
    "project_legacy_working_set",
]
