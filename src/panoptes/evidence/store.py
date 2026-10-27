"""证据持久化（011 data-model §11）。

**所有查询都带作用域**：Observation 用 `tenant_id + user_id`，Claim 同样；
跨租户与不存在同形（返回 None，由 API 统一 404）。这里不做任何“管理员可绕过”
的旁路——权限判断在 API 层，数据层只保证最小作用域。
"""

from __future__ import annotations

import json
from typing import Any

from ..platform.db import Database, now_iso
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
