"""证据持久化（011 data-model §11）。

**所有查询都带作用域**：Observation 用 `tenant_id + user_id`，Claim 同样；
跨租户与不存在同形（返回 None，由 API 统一 404）。这里不做任何“管理员可绕过”
的旁路——权限判断在 API 层，数据层只保证最小作用域。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from ..platform.db import Database, now_iso
from . import graph as graph_domain
from .models import (
    Citation,
    Claim,
    ClaimReview,
    ClaimSubject,
    EvidenceRuleError,
    LocalizedText,
    Observation,
    TimeRange,
    assert_transition,
)

OBS_COLUMNS = (
    "observation_id, tenant_id, user_id, run_id, task_id, video_id, source_type, source_id,"
    " t_start, t_end, modality, content_json, method_json, confidence_json,"
    " evidence_ref_json, region_json, created_at"
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(raw: str, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def create_observation(db: Database, obs: Observation, *, run_id: str = "",
                       task_id: str = "", video_id: str = "") -> dict:
    """写入一条 Observation；重复 id 直接失败（证据不可静默覆盖）。"""
    with db.tx() as cur:
        cur.execute(
            f"INSERT INTO observations ({OBS_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                obs.observation_id, obs.tenant_id, obs.user_id, run_id, task_id, video_id,
                obs.source.type, obs.source.id, obs.time.start_s, obs.time.end_s,
                obs.modality, _json(obs.content.model_dump(mode="json")),
                _json(obs.method.model_dump(mode="json")),
                _json(obs.confidence.model_dump(mode="json")),
                _json(obs.evidence_ref.model_dump(mode="json") if obs.evidence_ref else {}),
                _json(obs.region.model_dump(mode="json") if obs.region else {}),
                obs.created_at,
            ),
        )
    return observation_dict(obs, run_id=run_id, task_id=task_id, video_id=video_id)


def observation_dict(obs: Observation, *, run_id: str = "", task_id: str = "",
                     video_id: str = "") -> dict:
    return {
        **obs.model_dump(mode="json", exclude_none=True),
        "run_id": run_id, "task_id": task_id, "video_id": video_id,
    }


def _obs_from_row(row: Any) -> dict:
    data = dict(row)
    return {
        "observation_id": data["observation_id"],
        "tenant_id": data["tenant_id"],
        "user_id": data["user_id"],
        "run_id": data.get("run_id", ""),
        "task_id": data.get("task_id", ""),
        "video_id": data.get("video_id", ""),
        "source": {"type": data["source_type"], "id": data["source_id"]},
        "time": {
            "start_s": float(data.get("t_start") or 0.0),
            "end_s": float(data.get("t_end") or 0.0),
            "timezone": "UTC",
            "alignment": "unknown",
        },
        "modality": data["modality"],
        "content": _loads(data.get("content_json", ""), {}),
        "method": _loads(data.get("method_json", ""), {}),
        "confidence": _loads(data.get("confidence_json", ""), {}),
        "evidence_ref": _loads(data.get("evidence_ref_json", ""), {}) or None,
        "region": _loads(data.get("region_json", ""), {}) or None,
        "created_at": data["created_at"],
    }


def get_observation(db: Database, tenant_id: str, user_id: str, observation_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM observations WHERE observation_id = ? AND tenant_id = ? AND user_id = ?",
        (observation_id, tenant_id, user_id),
    )
    return _obs_from_row(row) if row else None


def list_observations(db: Database, tenant_id: str, user_id: str, *,
                      run_id: str = "", task_id: str = "", video_id: str = "",
                      start_s: float | None = None, end_s: float | None = None,
                      source_type: str = "", modality: str = "",
                      label: str = "", limit: int = 200) -> list[dict]:
    """按作用域与时间/来源/类型过滤 Observation。

    时间过滤用**区间相交**（`t_end >= start AND t_start <= end`），不是“起点落在
    窗口内”：一次观察可能横跨接触时刻，用起点过滤会把接触帧漏掉。
    """
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if video_id:
        clauses.append("video_id = ?")
        params.append(video_id)
    if start_s is not None:
        clauses.append("t_end >= ?")
        params.append(float(start_s))
    if end_s is not None:
        clauses.append("t_start <= ?")
        params.append(float(end_s))
    if source_type:
        clauses.append("source_type = ?")
        params.append(source_type)
    if modality:
        clauses.append("modality = ?")
        params.append(modality)
    params.append(max(1, min(int(limit or 200), 1000)))
    rows = db.query(
        f"SELECT * FROM observations WHERE {' AND '.join(clauses)}"
        " ORDER BY t_start, created_at DESC, observation_id DESC LIMIT ?",
        tuple(params),
    )
    result = [_obs_from_row(row) for row in rows]
    if label:
        result = [row for row in result
                  if str((row.get("content") or {}).get("label") or "") == label]
    return result


def _claim_from_rows(db: Database, row: Any) -> dict:
    data = dict(row)
    ev_rows = db.query(
        "SELECT observation_id, role, weight, note FROM claim_evidence WHERE claim_id = ?"
        " ORDER BY role, observation_id",
        (data["claim_id"],),
    )
    evidence_ids = [r["observation_id"] for r in ev_rows if r["role"] == "support"]
    counter_ids = [r["observation_id"] for r in ev_rows if r["role"] == "counter"]
    return {
        "claim_id": data["claim_id"],
        "tenant_id": data["tenant_id"],
        "user_id": data["user_id"],
        "run_id": data.get("run_id", ""),
        "task_id": data.get("task_id", ""),
        "pack_id": data.get("pack_id", ""),
        "statement": {
            "zh": data.get("statement_zh", ""),
            "en": data.get("statement_en", ""),
        },
        "subject": {"type": data.get("subject_type", "event"), "id": data.get("subject_id", "")},
        "predicate": data.get("predicate", ""),
        "value": _loads(data.get("value_json", ""), None),
        "state": data.get("state", "unverified"),
        "confidence": _loads(data.get("confidence_json", ""), {}),
        "evidence_ids": evidence_ids,
        "counter_evidence_ids": counter_ids,
        "method": _loads(data.get("method_json", ""), {}),
        "review": _loads(data.get("review_json", ""), None),
        "citations": _loads(data.get("citations_json", ""), []),
        "high_risk": bool(data.get("high_risk")),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
    }


def create_claim(db: Database, claim: Claim, *, run_id: str = "", task_id: str = "",
                 pack_id: str = "", high_risk: bool = False,
                 min_evidence: int = 2, allow_single_evidence: bool = False,
                 single_evidence_reason: str = "") -> dict:
    """校验并写入 Claim（含 claim_evidence 关联）。"""
    claim.validate_publishable(
        min_evidence=min_evidence,
        allow_single_evidence=allow_single_evidence,
        single_evidence_reason=single_evidence_reason,
        high_risk=high_risk,
    )
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO claims (claim_id, tenant_id, user_id, run_id, task_id, pack_id,"
            " statement_zh, statement_en, subject_type, subject_id, predicate, value_json,"
            " state, confidence_json, method_json, review_json, citations_json, high_risk,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                claim.claim_id, claim.tenant_id, claim.user_id, run_id, task_id, pack_id,
                claim.statement.zh, claim.statement.en,
                claim.subject.type, claim.subject.id, claim.predicate, _json(claim.value),
                claim.state, _json(claim.confidence.model_dump(mode="json")),
                _json(claim.method.model_dump(mode="json")),
                _json(claim.review.model_dump(mode="json") if claim.review else None),
                _json([c.model_dump(mode="json", exclude_none=True) for c in claim.citations]),
                1 if high_risk else 0, claim.created_at or now, now,
            ),
        )
        for obs_id in claim.evidence_ids:
            cur.execute(
                "INSERT INTO claim_evidence (claim_id, observation_id, role, weight, note)"
                " VALUES (?,?,?,?,?)",
                (claim.claim_id, obs_id, "support", 1.0, ""),
            )
        for obs_id in claim.counter_evidence_ids:
            cur.execute(
                "INSERT INTO claim_evidence (claim_id, observation_id, role, weight, note)"
                " VALUES (?,?,?,?,?)",
                (claim.claim_id, obs_id, "counter", 1.0, ""),
            )
    result = get_claim(db, claim.tenant_id, claim.user_id, claim.claim_id)
    assert result is not None
    return result


def get_claim(db: Database, tenant_id: str, user_id: str, claim_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM claims WHERE claim_id = ? AND tenant_id = ? AND user_id = ?",
        (claim_id, tenant_id, user_id),
    )
    return _claim_from_rows(db, row) if row else None


def list_claims(db: Database, tenant_id: str, user_id: str, *, run_id: str = "",
                task_id: str = "", state: str = "", limit: int = 200) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if state:
        clauses.append("state = ?")
        params.append(state)
    params.append(max(1, min(int(limit or 200), 1000)))
    rows = db.query(
        f"SELECT * FROM claims WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC, claim_id DESC LIMIT ?",
        tuple(params),
    )
    return [_claim_from_rows(db, row) for row in rows]


def update_claim_state(db: Database, tenant_id: str, user_id: str, claim_id: str,
                       target: str, *, review: dict | None = None,
                       note: str = "") -> dict:
    current = get_claim(db, tenant_id, user_id, claim_id)
    if not current:
        raise EvidenceRuleError("claim_not_found", claim_id)
    assert_transition(str(current["state"]), target)
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "UPDATE claims SET state = ?, review_json = COALESCE(?, review_json),"
            " updated_at = ? WHERE claim_id = ? AND tenant_id = ? AND user_id = ?",
            (target, _json(review) if review is not None else None, now,
             claim_id, tenant_id, user_id),
        )
    fresh = get_claim(db, tenant_id, user_id, claim_id)
    assert fresh is not None
    return fresh


def resolve_citation(db: Database, tenant_id: str, user_id: str, citation: Citation) -> Citation:
    """解析一条引用；不存在/越权返回 accessible=False（调用方阻止发布）。"""
    obs = get_observation(db, tenant_id, user_id, citation.observation_id)
    return citation.model_copy(update={
        "accessible": obs is not None,
        "checked_at": now_iso(),
    })


def validate_citations(db: Database, tenant_id: str, user_id: str,
                       citations: list[Citation]) -> list[Citation]:
    resolved = [resolve_citation(db, tenant_id, user_id, c) for c in citations]
    bad = [c.citation_id for c in resolved if not c.accessible]
    if bad:
        raise EvidenceRuleError(
            "citation_unresolvable",
            "引用无法解析或超出当前账号权限：" + ", ".join(bad[:5]),
        )
    return resolved


def independent_evidence_count(observations: list[dict]) -> int:
    """独立证据计数：按 (source.type, source.id, method.capability_id) 去重。

    同一模型对同一帧的两次相似输出不算两个独立证据；测量 + 模型口供、
    不同帧、不同能力各自独立。
    """
    keys = {
        (
            str((o.get("source") or {}).get("type") or ""),
            str((o.get("source") or {}).get("id") or ""),
            str((o.get("method") or {}).get("capability_id") or ""),
        )
        for o in observations
    }
    return len(keys)


# ---------------------------------------------------------------------------
# 便捷构造器（供 Agent 合成层使用；ID 由调用方传入，避免隐藏随机性）
# ---------------------------------------------------------------------------
def make_observation(*, observation_id: str, tenant_id: str, user_id: str,
                     source_type: str, source_id: str, modality: str,
                     summary: LocalizedText, capability_id: str, version: str,
                     score: float = 0.0, calibrated: bool = False,
                     confidence_source: str = "model",
                     start_s: float = 0.0, end_s: float = 0.0,
                     timezone: str = "UTC", alignment: str = "unknown",
                     frame_path: str = "", clip_path: str = "",
                     label: str = "", attributes: dict | None = None,
                     value: Any = None, region: dict | None = None) -> Observation:
    from .models import Confidence, EvidenceRef, Method, ObservationContent, Region, Source

    return Observation(
        observation_id=observation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        source=Source(type=source_type, id=source_id),
        time=TimeRange(start_s=start_s, end_s=end_s, timezone=timezone, alignment=alignment),
        modality=modality,  # type: ignore[arg-type]
        content=ObservationContent(
            summary=summary, label=label, attributes=attributes or {}, value=value),
        method=Method(capability_id=capability_id, version=version),
        confidence=Confidence(score=min(1.0, max(0.0, float(score))),
                              calibrated=calibrated, source=confidence_source),  # type: ignore[arg-type]
        evidence_ref=EvidenceRef(frame_path=frame_path, clip_path=clip_path),
        region=Region(**region) if region else None,
    )


def make_claim(*, claim_id: str, tenant_id: str, user_id: str,
               statement: LocalizedText, subject: ClaimSubject, predicate: str,
               value: Any, state: str, score: float, evidence_ids: list[str],
               counter_evidence_ids: list[str] | None = None,
               fusion: str = "evidence_fusion@1", version: str = "1.0.0",
               citations: list[Citation] | None = None,
               review_required: bool = False, calibrated: bool = False,
               confidence_source: str = "fusion") -> Claim:
    from .models import ClaimMethod, Confidence

    return Claim(
        claim_id=claim_id,
        tenant_id=tenant_id,
        user_id=user_id,
        statement=statement,
        subject=subject,
        predicate=predicate,
        value=value,
        state=state,  # type: ignore[arg-type]
        confidence=Confidence(score=min(1.0, max(0.0, float(score))),
                              calibrated=calibrated, source=confidence_source),  # type: ignore[arg-type]
        evidence_ids=evidence_ids,
        counter_evidence_ids=counter_evidence_ids or [],
        method=ClaimMethod(fusion=fusion, version=version),
        review=ClaimReview(required=review_required),
        citations=citations or [],
    )

def delete_for_task(db: Database, tenant_id: str, task_id: str) -> dict:
    """删除任务派生的证据/Claim（FR-057）；审计与运行记录不在本函数内删除。"""
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM claim_evidence WHERE claim_id IN"
            " (SELECT claim_id FROM claims WHERE tenant_id = ? AND task_id = ?)",
            (tenant_id, task_id),
        )
        cur.execute("DELETE FROM claims WHERE tenant_id = ? AND task_id = ?",
                    (tenant_id, task_id))
        cur.execute("DELETE FROM observations WHERE tenant_id = ? AND task_id = ?",
                    (tenant_id, task_id))
    return {"task_id": task_id, "deleted": True}


# ---------------------------------------------------------------------------
# 043 T066: typed EvidenceGraph persistence on the additive V30 schema
# ---------------------------------------------------------------------------


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
        allow_nan=False,
    )


def _at(value: datetime | str | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(value: datetime | str) -> str:
    return value.isoformat() if isinstance(value, datetime) else value


def _typed_claim(row: Any) -> graph_domain.Claim | None:
    if row is None:
        return None
    review = _loads(dict(row).get("review_json", ""), {})
    payload = review.get("typed_claim") if isinstance(review, dict) else None
    if not isinstance(payload, dict):
        return None
    return graph_domain.Claim.model_validate(payload)


def _claim_reference(value: Any, claim_ids: set[str], key: str = "") -> bool:
    """Match structured Claim references, never arbitrary report prose."""
    if isinstance(value, dict):
        for child_key, child in value.items():
            if child_key == "claim_id" and str(child) in claim_ids:
                return True
            if child_key in {"claim_ids", "requested_claim_ids", "head_claim_ids"}:
                if isinstance(child, list) and claim_ids.intersection(str(item) for item in child):
                    return True
            if _claim_reference(child, claim_ids, child_key):
                return True
    elif isinstance(value, list):
        return any(_claim_reference(item, claim_ids, key) for item in value)
    return False


_VERSION_FAMILIES: dict[str, tuple[str, str]] = {
    "hypothesis": ("hypothesis_id", "hypotheses"),
    "memory": ("memory_id", "memories"),
    "instance": ("instance_id", "instances"),
    "report": ("report_id", "reports"),
    "answer": ("answer_id", "answers"),
}
_INACCESSIBLE_VERSION_STATUSES = frozenset({"stale", "withdrawn", "superseded", "rejected"})


def _version_reference_ids(value: Any) -> set[str]:
    """Collect typed reference ids, excluding free prose and scalar measurements."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"supersedes", "stale_reason"}:
                continue
            if key == "id" and isinstance(child, str):
                found.add(child)
            elif key.endswith("_id") and isinstance(child, str):
                found.add(child)
            elif key.endswith("_ids") and isinstance(child, (list, tuple)):
                found.update(str(item) for item in child if isinstance(item, (str, int)))
            else:
                found.update(_version_reference_ids(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            found.update(_version_reference_ids(child))
    return found


def _graph_fingerprint(graph: graph_domain.EvidenceGraph) -> str:
    payload = graph.model_dump(mode="json")
    id_fields = {
        "observations": "observation_id",
        "measurements": "measurement_id",
        "relations": "relation_id",
        "claims": "claim_id",
        "citations": "citation_id",
        "verifications": "verification_id",
    }
    for field, id_field in id_fields.items():
        payload[field] = sorted(payload[field], key=lambda item: str(item.get(id_field, "")))
    payload["head_claim_ids"] = sorted(payload["head_claim_ids"])
    return _canonical_json(payload)


class EvidenceStoreError(ValueError):
    """Safe, bilingual storage failure; resource details are not echoed across owners."""

    status_code = 422
    http_status = 422
    code = "evidence_store_error"
    default_message = {"zh": "证据写入被拒绝。", "en": "The evidence request was rejected."}

    def __init__(self, code: str = "", detail: str = "") -> None:
        self.code = code or self.code
        self.message = dict(self.default_message)
        super().__init__(detail or self.code)


class EvidenceNotFound(EvidenceStoreError):
    status_code = 404
    http_status = 404
    code = "not_found"
    default_message = {"zh": "资源不存在", "en": "Resource not found"}


class EvidenceRevisionConflict(EvidenceStoreError):
    status_code = 409
    http_status = 409
    code = "revision_conflict"
    default_message = {
        "zh": "证据修订已变化，请基于最新修订重试。",
        "en": "The evidence revision changed; retry against the latest revision.",
    }


class EvidenceGraphStore:
    """Append-only V30 graph repository with a fixed tenant+user content scope.

    Observation bodies are immutable in ``observations``.  Measurements,
    Relations, Citations and graph/dependency facts use V30 evidence edges.
    Every Claim revision is a new ``investigation_findings`` row; no method in
    this class updates an old Claim or rewrites historical report content.
    """

    def __init__(self, db: Database, *, tenant_id: str, user_id: str) -> None:
        if not str(tenant_id or "").strip() or not str(user_id or "").strip():
            raise ValueError("EvidenceGraphStore requires tenant_id and user_id")
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id

    def _owner_ok(self, graph: graph_domain.EvidenceGraph) -> bool:
        return graph.tenant_id == self.tenant_id and graph.user_id == self.user_id

    @staticmethod
    def _blank(graph: graph_domain.EvidenceGraph) -> graph_domain.EvidenceGraph:
        return graph_domain.EvidenceGraph(
            evidence_graph_id=graph.evidence_graph_id,
            investigation_id=graph.investigation_id,
            tenant_id=graph.tenant_id,
            user_id=graph.user_id,
            revision=1,
            as_of=graph.as_of,
            status=graph.status,
            policy_version=graph.policy_version,
            observations=[],
            measurements=[],
            relations=[],
            claims=[],
            citations=[],
            verifications=[],
            head_claim_ids=[],
            supersedes_graph_id=graph.supersedes_graph_id,
        )

    def _validate_graph(self, graph: graph_domain.EvidenceGraph) -> None:
        """Replay all runtime gates even if a caller constructed a projection directly."""
        replay = self._blank(graph)
        for item in sorted(graph.observations, key=lambda row: (row.created_at, row.observation_id)):
            replay.add_observation(item)
        for item in sorted(graph.measurements, key=lambda row: (row.as_of, row.measurement_id)):
            replay.add_measurement(item)
        for item in sorted(graph.relations, key=lambda row: (row.as_of, row.relation_id)):
            replay.add_relation(item)
        replay.verifications = [dict(item) for item in graph.verifications]
        for item in sorted(graph.citations, key=lambda row: row.citation_id):
            replay.add_citation(item)
        for item in sorted(graph.claims, key=lambda row: (row.as_of, row.revision, row.claim_id)):
            replay.add_claim(item)

    @staticmethod
    def _edge_id(*parts: Any) -> str:
        digest = hashlib.sha256(_canonical_json(parts).encode("utf-8")).hexdigest()
        return f"edge_{digest}"

    def _lock_investigation(self, cur: Any, investigation_id: str) -> None:
        suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
        row = cur.execute(
            "SELECT investigation_id FROM investigations WHERE investigation_id = ?"
            " AND tenant_id = ? AND user_id = ?" + suffix,
            (investigation_id, self.tenant_id, self.user_id),
        ).fetchone()
        if row is None:
            raise EvidenceNotFound()

    def _persist_observation(
        self,
        cur: Any,
        observation: graph_domain.Observation,
    ) -> None:
        payload = observation.model_dump(mode="json")
        row = cur.execute(
            "SELECT * FROM observations WHERE observation_id = ?",
            (observation.observation_id,),
        ).fetchone()
        if row is not None:
            data = dict(row)
            if data["tenant_id"] != self.tenant_id or data["user_id"] != self.user_id:
                raise EvidenceNotFound()
            if _canonical_json(_loads(data.get("content_json", ""), {})) != _canonical_json(payload):
                raise EvidenceRevisionConflict("immutable_observation_conflict")
            return
        columns = [item.strip() for item in OBS_COLUMNS.split(",")] + [
            "tool_invocation_id", "timebase_id", "semantic_status", "validity_json"
        ]
        values = (
            observation.observation_id,
            self.tenant_id,
            self.user_id,
            "",
            "",
            "",
            observation.observation_type,
            observation.source_id,
            observation.window.t_start,
            observation.window.t_end,
            observation.modality,
            _canonical_json(payload),
            _canonical_json(observation.method.model_dump(mode="json")),
            "{}",
            _canonical_json([item.model_dump(mode="json") for item in observation.raw_artifact_refs]),
            _canonical_json(observation.roi.model_dump(mode="json")),
            observation.created_at.isoformat(),
            observation.tool_invocation_id,
            observation.timebase_id,
            observation.semantic_status,
            _canonical_json(observation.validity.model_dump(mode="json")),
        )
        cur.execute(
            f"INSERT INTO observations ({','.join(columns)})"
            f" VALUES ({','.join('?' for _ in columns)})",
            values,
        )

    def _persist_edge(
        self,
        cur: Any,
        *,
        investigation_id: str,
        revision: int,
        edge_kind: str,
        from_kind: str,
        from_id: str,
        to_kind: str,
        to_id: str,
        payload: dict[str, Any],
        as_of: datetime | str,
        supersedes: Sequence[str] = (),
    ) -> None:
        edge_id = self._edge_id(
            investigation_id, revision, edge_kind, from_kind, from_id, to_kind, to_id
        )
        edge_as_of = _iso(as_of)
        payload_json = _canonical_json(payload)
        supersedes_json = _canonical_json(list(supersedes))
        row = cur.execute(
            "SELECT * FROM investigation_evidence_edges WHERE edge_id = ?",
            (edge_id,),
        ).fetchone()
        if row is not None:
            data = dict(row)
            same = (
                data["tenant_id"] == self.tenant_id
                and data["user_id"] == self.user_id
                and data["investigation_id"] == investigation_id
                and int(data["revision"]) == revision
                and data["edge_kind"] == edge_kind
                and data["payload_json"] == payload_json
                and data["as_of"] == edge_as_of
                and data["supersedes_json"] == supersedes_json
            )
            if not same:
                raise EvidenceRevisionConflict("immutable_evidence_edge_conflict")
            return
        cur.execute(
            "INSERT INTO investigation_evidence_edges (edge_id, investigation_id, tenant_id,"
            " user_id, revision, edge_kind, from_kind, from_id, to_kind, to_id, payload_json,"
            " as_of, supersedes_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                edge_id,
                investigation_id,
                self.tenant_id,
                self.user_id,
                revision,
                edge_kind,
                from_kind,
                from_id,
                to_kind,
                to_id,
                payload_json,
                edge_as_of,
                supersedes_json,
                edge_as_of,
            ),
        )

    def _persist_claim(
        self,
        cur: Any,
        investigation_id: str,
        claim: graph_domain.Claim,
    ) -> None:
        payload = claim.model_dump(mode="json")
        row = cur.execute(
            "SELECT * FROM investigation_findings WHERE finding_id = ?",
            (claim.claim_id,),
        ).fetchone()
        if row is not None:
            data = dict(row)
            if (
                data["investigation_id"] != investigation_id
                or data["tenant_id"] != self.tenant_id
                or data["user_id"] != self.user_id
            ):
                raise EvidenceNotFound()
            existing = _typed_claim(data)
            if existing is None or _canonical_json(existing.model_dump(mode="json")) != _canonical_json(payload):
                raise EvidenceRevisionConflict("immutable_claim_conflict")
            return
        starts = [window.t_start for window in claim.scope.windows]
        ends = [window.t_end for window in claim.scope.windows]
        cur.execute(
            "INSERT INTO investigation_findings (finding_id, investigation_id, tenant_id, user_id,"
            " status, kind, t_start, t_end, statement_zh, statement_en, evidence_json, review_json,"
            " revision, deleted_at, created_at, claim_key, as_of, supersedes_json, lifecycle_state,"
            " claim_type, evidence_policy_json, body_eligible)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                claim.claim_id,
                investigation_id,
                self.tenant_id,
                self.user_id,
                claim.status,
                claim.claim_type,
                min(starts),
                max(ends),
                claim.statement.zh,
                claim.statement.en,
                _canonical_json(claim.evidence_ids),
                _canonical_json({"typed_claim": payload}),
                claim.revision,
                None,
                claim.recorded_at.isoformat(),
                claim.claim_key,
                claim.as_of.isoformat(),
                _canonical_json(claim.supersedes),
                claim.lifecycle_state,
                claim.claim_type,
                _canonical_json(claim.evidence_policy.model_dump(mode="json")),
                1 if claim.body_eligible else 0,
            ),
        )

    @staticmethod
    def _evidence_kind(graph: graph_domain.EvidenceGraph, evidence_id: str) -> str:
        if any(item.observation_id == evidence_id for item in graph.observations):
            return "observation"
        if any(item.measurement_id == evidence_id for item in graph.measurements):
            return "measurement"
        if any(item.relation_id == evidence_id for item in graph.relations):
            return "relation"
        return "artifact"

    def _persist_graph_facts(self, cur: Any, graph: graph_domain.EvidenceGraph) -> None:
        investigation_id = graph.investigation_id
        revision = graph.revision
        self._persist_edge(
            cur,
            investigation_id=investigation_id,
            revision=revision,
            edge_kind="graph",
            from_kind="investigation",
            from_id=investigation_id,
            to_kind="graph",
            to_id=graph.evidence_graph_id,
            payload={
                "schema_version": graph.schema_version,
                "status": graph.status,
                "policy_version": graph.policy_version,
                "head_claim_ids": graph.head_claim_ids,
                "supersedes_graph_id": graph.supersedes_graph_id,
            },
            as_of=graph.as_of,
            supersedes=[graph.supersedes_graph_id] if graph.supersedes_graph_id else [],
        )
        for item in graph.observations:
            self._persist_observation(cur, item)
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="observation",
                from_kind="investigation",
                from_id=investigation_id,
                to_kind="observation",
                to_id=item.observation_id,
                payload={},
                as_of=item.created_at,
                supersedes=item.supersedes,
            )
        for item in graph.measurements:
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="measurement",
                from_kind="observation",
                from_id=item.observation_id,
                to_kind="measurement",
                to_id=item.measurement_id,
                payload=item.model_dump(mode="json"),
                as_of=item.as_of,
                supersedes=item.supersedes,
            )
        for item in graph.relations:
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="relation",
                from_kind=self._evidence_kind(graph, item.evidence_ids[0]),
                from_id=item.evidence_ids[0],
                to_kind="relation",
                to_id=item.relation_id,
                payload=item.model_dump(mode="json"),
                as_of=item.as_of,
                supersedes=item.supersedes,
            )
            if item.predicate == "refines" and len(item.evidence_ids) >= 2:
                self._persist_edge(
                    cur,
                    investigation_id=investigation_id,
                    revision=revision,
                    edge_kind="refines",
                    from_kind=self._evidence_kind(graph, item.evidence_ids[0]),
                    from_id=item.evidence_ids[0],
                    to_kind=self._evidence_kind(graph, item.evidence_ids[1]),
                    to_id=item.evidence_ids[1],
                    payload={"kind": "refines", "src": item.evidence_ids[0], "dst": item.evidence_ids[1], "purpose": "verify"},
                    as_of=item.as_of,
                )
            for evidence_id in item.mechanism_evidence_ids:
                self._persist_edge(
                    cur,
                    investigation_id=investigation_id,
                    revision=revision,
                    edge_kind="mechanism_evidence",
                    from_kind=self._evidence_kind(graph, evidence_id),
                    from_id=evidence_id,
                    to_kind="relation",
                    to_id=item.relation_id,
                    payload={},
                    as_of=item.as_of,
                )
        claims = {item.claim_id: item for item in graph.claims}
        for item in graph.claims:
            self._persist_claim(cur, investigation_id, item)
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="claim",
                from_kind="investigation",
                from_id=investigation_id,
                to_kind="claim",
                to_id=item.claim_id,
                payload={"claim_key": item.claim_key},
                as_of=item.as_of,
                supersedes=item.supersedes,
            )
            for evidence_id in item.evidence_ids:
                self._persist_edge(
                    cur,
                    investigation_id=investigation_id,
                    revision=revision,
                    edge_kind="claim_evidence",
                    from_kind=self._evidence_kind(graph, evidence_id),
                    from_id=evidence_id,
                    to_kind="claim",
                    to_id=item.claim_id,
                    payload={},
                    as_of=item.as_of,
                )
        for item in graph.citations:
            claim = claims[item.claim_id]
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="citation",
                from_kind="claim",
                from_id=item.claim_id,
                to_kind="citation",
                to_id=item.citation_id,
                payload=item.model_dump(mode="json"),
                as_of=claim.as_of,
            )
        for item in graph.verifications:
            claim_id = str(item.get("claim_id") or "")
            claim = claims.get(claim_id)
            self._persist_edge(
                cur,
                investigation_id=investigation_id,
                revision=revision,
                edge_kind="verification",
                from_kind="claim",
                from_id=claim_id,
                to_kind="verification",
                to_id=str(item["verification_id"]),
                payload=dict(item),
                as_of=item.get("as_of") or (claim.as_of if claim else graph.as_of),
            )

    def _propagate_stale(
        self,
        cur: Any,
        investigation_id: str,
        claim_ids: set[str],
        as_of: datetime,
        *,
        graph_revision: int,
        version_records: Sequence[dict[str, Any]] = (),
    ) -> None:
        if not claim_ids:
            return

        def heads(family: str) -> list[dict[str, Any]]:
            # ``db.query`` may use a different SQLite connection from ``cur`` and
            # therefore cannot see this transaction's newly appended version.  Merge
            # the in-flight facts explicitly so the old head is not staled again.
            records = {
                item["record_id"]: item
                for item in self.version_history(investigation_id, family)
            }
            for item in version_records:
                if item["family"] == family:
                    records[item["record_id"]] = item
            return self._version_heads(list(records.values()))

        affected = set(claim_ids)
        # Walk Claim → Hypothesis/Memory/Instance → Report → Answer over typed ids.
        # All heads and all stale successors are append-only facts in the same graph;
        # historical bodies and their original as_of remain readable.
        changed = True
        while changed:
            changed = False
            for family in _VERSION_FAMILIES:
                for item in heads(family):
                    references = _version_reference_ids(item.get("record") or item)
                    if references.intersection(affected) and item["record_id"] not in affected:
                        affected.add(item["record_id"])
                        changed = True
        for family in _VERSION_FAMILIES:
            for item in heads(family):
                if item["record_id"] not in affected or not item.get("accessible", True):
                    continue
                status = "withdrawn" if family == "memory" else "stale"
                new_id = f"{item['record_id']}_stale_{int(item['revision']) + 1}"
                body = dict(item.get("record") or {})
                id_field = _VERSION_FAMILIES[family][0]
                body.update({
                    id_field: new_id,
                    "record_key": item["record_key"],
                    "revision": int(item["revision"]) + 1,
                    "supersedes": [item["record_id"]],
                    "as_of": as_of.isoformat(),
                    "recorded_at": as_of.isoformat(),
                    "status": status,
                    "stale_reason": {
                        "zh": "上游证据版本已撤回或替换。",
                        "en": "An upstream evidence revision was withdrawn or superseded.",
                    },
                })
                stale = {
                    **item,
                    "record_id": new_id,
                    "revision": int(item["revision"]) + 1,
                    "supersedes": [item["record_id"]],
                    "as_of": as_of.isoformat(),
                    "recorded_at": as_of.isoformat(),
                    "status": status,
                    "accessible": False,
                    "record": body,
                }
                self._persist_version(cur, investigation_id, graph_revision, stale)

        rows = cur.execute(
            "SELECT report_id, report_version, report_json, status FROM reasoning_reports"
            " WHERE tenant_id = ? AND user_id = ?",
            (self.tenant_id, self.user_id),
        ).fetchall()
        for row in rows:
            data = dict(row)
            if data["status"] == "stale":
                continue
            report = _loads(data["report_json"], {})
            if not (
                _claim_reference(report, claim_ids)
                or _version_reference_ids(report).intersection(affected)
            ):
                continue
            cur.execute(
                "UPDATE reasoning_reports SET status = 'stale' WHERE report_id = ?"
                " AND report_version = ? AND tenant_id = ? AND user_id = ?",
                (data["report_id"], data["report_version"], self.tenant_id, self.user_id),
            )

        rows = cur.execute(
            "SELECT * FROM investigation_delivery_items WHERE investigation_id = ?"
            " AND tenant_id = ? AND user_id = ? ORDER BY delivery_id, revision",
            (investigation_id, self.tenant_id, self.user_id),
        ).fetchall()
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            data = dict(row)
            latest[data["delivery_id"]] = data
        for delivery_id, data in latest.items():
            requested = set(_loads(data["requested_claim_ids_json"], []))
            affected = sorted(requested.intersection(claim_ids))
            if not affected or data["status"] == "superseded":
                continue
            revision = int(data["revision"]) + 1
            validation = _loads(data["validation_json"], {})
            validation["superseded_by_claim_revision"] = {
                "claim_ids": affected,
                "as_of": as_of.isoformat(),
            }
            cur.execute(
                "INSERT INTO investigation_delivery_items (delivery_revision_id, investigation_id,"
                " tenant_id, user_id, delivery_id, contract_revision, kind, requirement, title_json,"
                " status, requested_claim_ids_json, artifact_refs_json, validation_json,"
                " missing_reason_json, alternatives_json, revision, as_of, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"{data['delivery_revision_id']}_superseded_{revision}",
                    investigation_id,
                    self.tenant_id,
                    self.user_id,
                    delivery_id,
                    data["contract_revision"],
                    data["kind"],
                    data["requirement"],
                    data["title_json"],
                    "superseded",
                    data["requested_claim_ids_json"],
                    data["artifact_refs_json"],
                    _canonical_json(validation),
                    data["missing_reason_json"],
                    data["alternatives_json"],
                    revision,
                    as_of.isoformat(),
                    data["created_at"],
                    as_of.isoformat(),
                ),
            )

    def save_graph(
        self,
        graph: graph_domain.EvidenceGraph,
        *,
        expected_revision: int | None = None,
        version_records: Sequence[dict[str, Any]] = (),
    ) -> graph_domain.EvidenceGraph:
        """Atomically append a graph revision and propagate superseded deliveries."""
        if not self._owner_ok(graph):
            raise EvidenceNotFound()
        self._validate_graph(graph)
        with self.db.tx() as cur:
            self._lock_investigation(cur, graph.investigation_id)
            current = self.find_graph(graph.investigation_id)
            actual_revision = current.revision if current else 0
            if expected_revision is not None and expected_revision != actual_revision:
                raise EvidenceRevisionConflict()
            if current is not None:
                if graph.revision < current.revision:
                    raise EvidenceRevisionConflict("graph_revision_regression")
                if graph.revision == current.revision:
                    if _graph_fingerprint(graph) != _graph_fingerprint(current):
                        raise EvidenceRevisionConflict("graph_revision_content_conflict")
                    return current
            old_claim_ids = {item.claim_id for item in current.claims} if current else set()
            new_claims = [item for item in graph.claims if item.claim_id not in old_claim_ids]
            superseded = {
                old_id
                for item in new_claims
                for old_id in item.supersedes
            }
            superseded.update(
                str(old_id)
                for version in version_records
                for old_id in version.get("supersedes", [])
            )
            self._persist_graph_facts(cur, graph)
            for version in version_records:
                self._persist_version(cur, graph.investigation_id, graph.revision, version)
            self._propagate_stale(
                cur, graph.investigation_id, superseded, graph.as_of,
                graph_revision=graph.revision,
                version_records=version_records,
            )
        return self.load_graph(graph.investigation_id)

    append_graph = save_graph

    def append_claim_revision(
        self,
        investigation_id: str,
        claim: graph_domain.Claim,
        *,
        citations: Sequence[graph_domain.Citation] = (),
        verifications: Sequence[dict[str, Any]] = (),
        expected_revision: int | None = None,
    ) -> graph_domain.Claim:
        graph = self.load_graph(investigation_id)
        for item in citations:
            graph.add_citation(item)
        known_verifications = {item.get("verification_id") for item in graph.verifications}
        for item in verifications:
            if item.get("verification_id") not in known_verifications:
                graph.verifications.append(dict(item))
        if claim.revision > 1 and claim.correction is None:
            raise EvidenceStoreError("claim_correction_required")
        try:
            graph.add_claim(claim)
        except graph_domain.EvidenceError as exc:
            if exc.code.startswith("claim_"):
                raise EvidenceRevisionConflict(exc.code) from exc
            raise
        self.save_graph(graph, expected_revision=expected_revision)
        return claim

    @staticmethod
    def _version_accessible(record: dict[str, Any]) -> bool:
        if record.get("accessible") is False or record.get("withdrawn") is True:
            return False
        if str(record.get("status") or "active") in _INACCESSIBLE_VERSION_STATUSES:
            return False
        body = record.get("record") if isinstance(record.get("record"), dict) else {}
        if body.get("accessible") is False or body.get("withdrawn") is True:
            return False
        if str(body.get("status") or record.get("status") or "active") in _INACCESSIBLE_VERSION_STATUSES:
            return False
        if record.get("family") == "memory":
            approval = body.get("approval_status", record.get("approval_status"))
            return approval == "approved"
        return True

    @classmethod
    def _version_heads(cls, records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        superseded = {old_id for item in records for old_id in item.get("supersedes", [])}
        latest: dict[str, dict[str, Any]] = {}
        for item in records:
            key = str(item["record_key"])
            if item["record_id"] not in superseded and (
                key not in latest or int(item["revision"]) > int(latest[key]["revision"])
            ):
                latest[key] = item
        result: list[dict[str, Any]] = []
        for item in sorted(latest.values(), key=lambda row: (row["record_key"], row["record_id"])):
            current = dict(item)
            current["accessible"] = cls._version_accessible(current)
            result.append(current)
        return result

    def _normalize_version(
        self,
        investigation_id: str,
        family: str,
        record: dict[str, Any],
        *,
        default_as_of: datetime,
    ) -> dict[str, Any]:
        if family not in _VERSION_FAMILIES:
            raise EvidenceStoreError("version_family_unknown")
        id_field = _VERSION_FAMILIES[family][0]
        record_id = str(record.get("record_id") or record.get(id_field) or "").strip()
        record_key = str(record.get("record_key") or record_id).strip()
        if not record_id or not record_key:
            raise EvidenceStoreError("version_identity_required")
        at = _at(record.get("as_of") or record.get("recorded_at") or default_as_of)
        recorded = _at(record.get("recorded_at") or at)
        assert at is not None and recorded is not None
        revision = int(record.get("revision") or 1)
        if revision < 1 or recorded < at:
            raise EvidenceStoreError("version_revision_invalid")
        body = dict(record)
        body[id_field] = record_id
        body["record_key"] = record_key
        body["revision"] = revision
        body["as_of"] = at.isoformat()
        body["recorded_at"] = recorded.isoformat()
        body["supersedes"] = [str(item) for item in record.get("supersedes") or []]
        normalized = {
            "family": family,
            "record_id": record_id,
            "record_key": record_key,
            "revision": revision,
            "as_of": at.isoformat(),
            "recorded_at": recorded.isoformat(),
            "supersedes": list(body["supersedes"]),
            "status": str(record.get("status") or "active"),
            "investigation_id": investigation_id,
            "record": body,
        }
        if "accessible" in record:
            normalized["accessible"] = bool(record["accessible"])
        if "approval_status" in record:
            normalized["approval_status"] = record["approval_status"]
        return normalized

    def _persist_version(
        self,
        cur: Any,
        investigation_id: str,
        graph_revision: int,
        record: dict[str, Any],
    ) -> None:
        self._persist_edge(
            cur,
            investigation_id=investigation_id,
            revision=graph_revision,
            edge_kind=record["family"],
            from_kind="investigation",
            from_id=investigation_id,
            to_kind=record["family"],
            to_id=record["record_id"],
            payload=record,
            as_of=record["as_of"],
            supersedes=record["supersedes"],
        )

    def version_history(
        self,
        investigation_id: str,
        family: str,
        *,
        record_key: str = "",
        as_of: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        """Replay one generic version family from the same V30 evidence-edge graph."""
        if family not in _VERSION_FAMILIES:
            raise EvidenceStoreError("version_family_unknown")
        clauses = [
            "investigation_id = ?", "tenant_id = ?", "user_id = ?", "edge_kind = ?",
        ]
        params: list[Any] = [investigation_id, self.tenant_id, self.user_id, family]
        cutoff = _at(as_of)
        if cutoff is not None:
            clauses.append("as_of <= ?")
            params.append(cutoff.isoformat())
        rows = self.db.query(
            "SELECT payload_json FROM investigation_evidence_edges WHERE " + " AND ".join(clauses)
            + " ORDER BY revision, as_of, edge_id",
            tuple(params),
        )
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            payload = _loads(dict(row)["payload_json"], {})
            if not isinstance(payload, dict) or not payload.get("record_id"):
                continue
            if record_key and payload.get("record_key") != record_key:
                continue
            latest[str(payload["record_id"])] = payload
        return sorted(
            latest.values(),
            key=lambda item: (item["record_key"], int(item["revision"]), item["as_of"], item["record_id"]),
        )

    def append_version(
        self,
        investigation_id: str,
        family: str,
        record: dict[str, Any],
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Append Hypothesis/Memory/Instance/Report/Answer without a second store."""
        graph = self.load_graph(investigation_id)
        normalized = self._normalize_version(
            investigation_id, family, dict(record), default_as_of=graph.as_of,
        )
        history = self.version_history(
            investigation_id, family, record_key=normalized["record_key"],
        )
        duplicate = next((item for item in history if item["record_id"] == normalized["record_id"]), None)
        if duplicate is not None:
            if _canonical_json(duplicate) != _canonical_json(normalized):
                raise EvidenceRevisionConflict("immutable_version_conflict")
            return duplicate
        if history:
            head = max(history, key=lambda item: int(item["revision"]))
            if normalized["revision"] != int(head["revision"]) + 1:
                raise EvidenceRevisionConflict("version_revision_not_incremental")
            if head["record_id"] not in normalized["supersedes"]:
                raise EvidenceRevisionConflict("version_supersedes_head_required")
            if normalized["as_of"] < head["as_of"]:
                raise EvidenceRevisionConflict("version_as_of_regression")
        elif normalized["revision"] != 1:
            raise EvidenceRevisionConflict("version_initial_revision_invalid")
        graph.revision += 1
        graph.as_of = max(graph.as_of, _at(normalized["as_of"]))
        self.save_graph(
            graph,
            expected_revision=expected_revision,
            version_records=[normalized],
        )
        return normalized

    def accessible_snapshot(
        self,
        investigation_id: str,
        as_of: datetime | str,
    ) -> dict[str, Any] | None:
        """Return the historical, access-labelled projection across dependent families."""
        graph = self.find_graph(investigation_id, as_of=as_of)
        if graph is None:
            return None
        cutoff = _at(as_of)
        assert cutoff is not None
        claims = []
        for claim in graph.claims_as_of(cutoff):
            item = claim.model_dump(mode="json")
            item["accessible"] = (
                claim.lifecycle_state == "active"
                and all(
                    citation.access_state == "accessible"
                    for typed in graph.citations if typed.claim_id == claim.claim_id
                    for citation in typed.locators
                )
            )
            item["answer_eligible"] = item["accessible"] and claim.body_eligible
            claims.append(item)
        result: dict[str, Any] = {
            "investigation_id": investigation_id,
            "as_of": cutoff.isoformat(),
            "claims": claims,
            "stale_claim_ids": sorted({
                old_id for claim in graph.claims_as_of(cutoff) for old_id in claim.supersedes
            }),
        }
        for family, (_id_field, plural) in _VERSION_FAMILIES.items():
            history = self.version_history(investigation_id, family, as_of=cutoff)
            result[plural] = self._version_heads(history)
        return result

    def answers_as_of(self, investigation_id: str, as_of: datetime | str) -> list[dict[str, Any]]:
        snapshot = self.accessible_snapshot(investigation_id, as_of)
        if snapshot is None:
            return []
        return [item for item in snapshot["answers"] if item["accessible"]]

    def report_family_as_of(self, investigation_id: str, as_of: datetime | str) -> list[dict[str, Any]]:
        snapshot = self.accessible_snapshot(investigation_id, as_of)
        if snapshot is None:
            return []
        return list(snapshot["reports"])

    def accessible_answer_snapshot(
        self,
        run_id: str,
        answer_version: int,
        *,
        investigation_id: str,
        as_of: datetime | str,
    ) -> dict[str, Any] | None:
        """Project an immutable 012 answer snapshot through the 043 revision graph.

        The answer/trace JSON is never rewritten.  ``accessible`` and ``stale`` are
        computed at the requested knowledge cutoff; denied and missing snapshots share
        the same ``None`` result, and stale bodies remain available for audit.
        """
        cutoff = _at(as_of)
        if cutoff is None:
            raise EvidenceStoreError("as_of_required")
        row = self.db.one(
            "SELECT * FROM reasoning_answer_snapshots WHERE run_id = ? AND answer_version = ?"
            " AND tenant_id = ? AND user_id = ?",
            (run_id, int(answer_version), self.tenant_id, self.user_id),
        )
        if row is None:
            return None
        data = dict(row)
        created = _at(data.get("created_at"))
        if created is None or created > cutoff:
            return None
        answer = _loads(data.get("answer_json", ""), {})
        trace = _loads(data.get("trace_json", ""), {})
        if not isinstance(answer, dict) or not isinstance(trace, dict):
            return None
        if str(trace.get("investigation_id") or "") != investigation_id:
            return None
        snapshot = self.accessible_snapshot(investigation_id, cutoff)
        if snapshot is None:
            return None
        stale_ids = set(snapshot["stale_claim_ids"])
        for claim in snapshot["claims"]:
            if not claim["accessible"]:
                stale_ids.add(claim["claim_id"])
        for _family, (_id_field, plural) in _VERSION_FAMILIES.items():
            for item in snapshot[plural]:
                if not item["accessible"]:
                    stale_ids.add(item["record_id"])
                    stale_ids.update(item.get("supersedes") or [])
        references = _version_reference_ids({"answer": answer, "trace": trace})
        reasons: list[str] = []
        if references.intersection(stale_ids):
            reasons.append("stale_claim_reference")
        if str(answer.get("status") or "") in _INACCESSIBLE_VERSION_STATUSES:
            reasons.append("answer_withdrawn")
        return {
            "snapshot_id": data["snapshot_id"],
            "run_id": run_id,
            "answer_version": int(answer_version),
            "investigation_id": investigation_id,
            "as_of": cutoff.isoformat(),
            "created_at": data["created_at"],
            "answer": answer,
            "trace": trace,
            "accessible": not reasons,
            "stale": "stale_claim_reference" in reasons,
            "reason_codes": reasons,
        }

    def withdraw_claim(
        self,
        investigation_id: str,
        claim_key: str,
        *,
        claim_id: str = "",
        as_of: datetime | str,
        reason: graph_domain.LocalizedText | dict[str, str],
        reviewer: graph_domain.Reviewer | dict[str, Any],
        basis_evidence_ids: Sequence[str],
        expected_revision: int | None = None,
    ) -> graph_domain.Claim:
        if not basis_evidence_ids:
            raise EvidenceStoreError("correction_evidence_required")
        graph = self.load_graph(investigation_id)
        candidates = [item for item in graph.claims if item.claim_key == claim_key]
        if not candidates:
            raise EvidenceNotFound()
        head = max(candidates, key=lambda item: item.revision)
        if head.lifecycle_state == "withdrawn":
            raise EvidenceRevisionConflict("claim_already_withdrawn")
        at = _at(as_of)
        assert at is not None
        new_id = claim_id or f"clm_{uuid.uuid4().hex}"
        payload = head.model_dump(mode="json")
        payload.update({
            "claim_id": new_id,
            "revision": head.revision + 1,
            "supersedes": [head.claim_id],
            "as_of": at.isoformat(),
            "recorded_at": at.isoformat(),
            "lifecycle_state": "withdrawn",
            "body_eligible": False,
            "correction": {
                "from_claim_ids": [head.claim_id],
                "to_claim_id": new_id,
                "reason": reason,
                "basis_evidence_ids": list(basis_evidence_ids),
                "reviewer": reviewer,
            },
        })
        withdrawn = graph_domain.Claim.model_validate(payload)
        return self.append_claim_revision(
            investigation_id,
            withdrawn,
            expected_revision=expected_revision,
        )

    def get_claim(self, investigation_id: str, claim_id: str) -> graph_domain.Claim:
        row = self.db.one(
            "SELECT * FROM investigation_findings WHERE finding_id = ? AND investigation_id = ?"
            " AND tenant_id = ? AND user_id = ?",
            (claim_id, investigation_id, self.tenant_id, self.user_id),
        )
        claim = _typed_claim(row)
        if claim is None:
            raise EvidenceNotFound()
        return claim

    def find_claim(self, investigation_id: str, claim_id: str) -> graph_domain.Claim | None:
        try:
            return self.get_claim(investigation_id, claim_id)
        except EvidenceNotFound:
            return None

    def claims_as_of(self, investigation_id: str, cutoff: datetime | str) -> list[graph_domain.Claim]:
        return self.load_graph(investigation_id, as_of=cutoff).claims_as_of(cutoff)

    def _graph_meta(
        self,
        investigation_id: str,
        *,
        as_of: datetime | str | None,
        revision: int | None,
        graph_id: str | None,
    ) -> dict[str, Any] | None:
        clauses = [
            "investigation_id = ?", "tenant_id = ?", "user_id = ?", "edge_kind = 'graph'"
        ]
        params: list[Any] = [investigation_id, self.tenant_id, self.user_id]
        cutoff = _at(as_of)
        if cutoff is not None:
            clauses.append("as_of <= ?")
            params.append(cutoff.isoformat())
        if revision is not None:
            clauses.append("revision = ?")
            params.append(revision)
        if graph_id:
            clauses.append("to_id = ?")
            params.append(graph_id)
        params.append(1)
        row = self.db.one(
            "SELECT * FROM investigation_evidence_edges WHERE " + " AND ".join(clauses)
            + " ORDER BY revision DESC LIMIT ?",
            tuple(params),
        )
        return dict(row) if row is not None else None

    def load_graph(
        self,
        investigation_id: str,
        *,
        as_of: datetime | str | None = None,
        revision: int | None = None,
        graph_id: str | None = None,
    ) -> graph_domain.EvidenceGraph:
        """Restore a graph at a revision or knowledge cutoff with tenant+user scoping."""
        meta = self._graph_meta(
            investigation_id, as_of=as_of, revision=revision, graph_id=graph_id
        )
        if meta is None and as_of is not None and revision is None:
            # A snapshot can contain several Claim revisions even when no graph
            # header happened to be saved at the requested knowledge cutoff.
            # Use the graph identity, then restore strictly by each fact's as_of.
            meta = self._graph_meta(
                investigation_id, as_of=None, revision=None, graph_id=graph_id
            )
        if meta is None:
            raise EvidenceNotFound()
        requested_cutoff = _at(as_of)
        cutoff = requested_cutoff or datetime.fromisoformat(meta["as_of"])
        rows = self.db.query(
            "SELECT * FROM investigation_evidence_edges WHERE investigation_id = ?"
            " AND tenant_id = ? AND user_id = ? AND revision <= ? AND as_of <= ?"
            " ORDER BY revision, edge_id",
            (investigation_id, self.tenant_id, self.user_id, meta["revision"], cutoff.isoformat()),
        )
        edges = [dict(row) for row in rows]
        # Every graph revision carries an immutable projection of prior nodes.
        # Collapse those repeated references to one node per typed identifier.
        node_kinds = {"observation", "measurement", "relation", "claim", "citation", "verification"}
        latest_nodes: dict[tuple[str, str], dict[str, Any]] = {}
        for edge in edges:
            if edge["edge_kind"] not in node_kinds:
                continue
            key = (edge["edge_kind"], edge["to_id"])
            if key not in latest_nodes or edge["revision"] >= latest_nodes[key]["revision"]:
                latest_nodes[key] = edge
        node_edges = list(latest_nodes.values())
        observations: list[graph_domain.Observation] = []
        for edge in (item for item in node_edges if item["edge_kind"] == "observation"):
            row = self.db.one(
                "SELECT * FROM observations WHERE observation_id = ? AND tenant_id = ? AND user_id = ?",
                (edge["to_id"], self.tenant_id, self.user_id),
            )
            if row is None:
                continue
            payload = _loads(dict(row).get("content_json", ""), {})
            item = graph_domain.Observation.model_validate(payload)
            if item.created_at <= cutoff:
                observations.append(item)
        measurements = [
            graph_domain.Measurement.model_validate(_loads(edge["payload_json"], {}))
            for edge in node_edges
            if edge["edge_kind"] == "measurement"
        ]
        relations = [
            graph_domain.Relation.model_validate(_loads(edge["payload_json"], {}))
            for edge in node_edges
            if edge["edge_kind"] == "relation"
        ]
        claims: list[graph_domain.Claim] = []
        for edge in (item for item in node_edges if item["edge_kind"] == "claim"):
            claim = self.find_claim(investigation_id, edge["to_id"])
            if claim is not None and claim.as_of <= cutoff:
                claims.append(claim)
        claim_ids = {item.claim_id for item in claims}
        citations = [
            graph_domain.Citation.model_validate(_loads(edge["payload_json"], {}))
            for edge in node_edges
            if edge["edge_kind"] == "citation"
            and _loads(edge["payload_json"], {}).get("claim_id") in claim_ids
        ]
        verifications = [
            _loads(edge["payload_json"], {})
            for edge in node_edges
            if edge["edge_kind"] == "verification"
            and _loads(edge["payload_json"], {}).get("claim_id") in claim_ids
        ]
        superseded = {old_id for item in claims for old_id in item.supersedes}
        heads = sorted(item.claim_id for item in claims if item.claim_id not in superseded)
        graph_payload = _loads(meta["payload_json"], {})
        return graph_domain.EvidenceGraph(
            evidence_graph_id=meta["to_id"],
            investigation_id=investigation_id,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            revision=int(meta["revision"]),
            as_of=requested_cutoff or datetime.fromisoformat(meta["as_of"]),
            status=graph_payload["status"],
            policy_version=graph_payload["policy_version"],
            observations=sorted(observations, key=lambda row: (row.created_at, row.observation_id)),
            measurements=sorted(measurements, key=lambda row: (row.as_of, row.measurement_id)),
            relations=sorted(relations, key=lambda row: (row.as_of, row.relation_id)),
            claims=sorted(claims, key=lambda row: (row.as_of, row.revision, row.claim_id)),
            citations=sorted(citations, key=lambda row: row.citation_id),
            verifications=verifications,
            head_claim_ids=heads,
            supersedes_graph_id=graph_payload.get("supersedes_graph_id"),
        )

    get_graph = load_graph

    def find_graph(self, investigation_id: str, **kwargs: Any) -> graph_domain.EvidenceGraph | None:
        try:
            return self.load_graph(investigation_id, **kwargs)
        except EvidenceNotFound:
            return None


# Concise alias for callers that already import the 011 function-based store.
GraphStore = EvidenceGraphStore
