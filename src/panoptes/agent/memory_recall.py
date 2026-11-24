"""跨视频记忆检索（033 T104 / FR-059/060/061）。

覆盖五类记忆：事件（investigation_events）、实体（investigation_entities）、
时间线摘要（memory_summaries）、负结论（negative_findings）与 EvidenceUnit。四条纪律：

1. **租户+属主隔离**：每条 SQL 都带 `tenant_id + user_id`；
2. **统一撤回过滤**：与 `evidence.memory` 共用 `NOT EXISTS`（043 T095）；
3. **真实索引代际**：当前代已变化时，旧 event/negative/EvidenceUnit 不进入当前读；
4. **词法不是语义**：没有 embedder 时 `semantic_used=False` 且 `degraded`
   写明“仅词法”；有 embedder 时对候选做一次余弦重排。**未命中不等于不存在**
   （`note_*` 固定声明）。

空查询返回 `reason_code="empty_query"`；单类查询失败（缺表/坏数据）只把该类标
`unavailable`，不影响其它类。
"""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any, Sequence

from ..evidence import memory as memory_mod
from .loop import fingerprint as fingerprint_mod

KINDS: tuple[str, ...] = ("event", "entity", "timeline", "negative", "evidence_unit")

_NOTE_ZH = "仅候选，不是证据或身份确认；词法/向量未命中不等于不存在（索引覆盖有限）"
_NOTE_EN = ("candidates only, not evidence or identity confirmation; lexical/vector "
            "misses are not evidence of absence (index coverage is limited)")
_INVALID_GENERATIONS = frozenset({"ready", "missing", "unknown", "null", "0"})


def _query(db: Any, sql: str, params: tuple) -> tuple[list[dict[str, Any]], bool]:
    try:
        return [dict(row) for row in db.query(sql, params)], True
    except (sqlite3.OperationalError, TypeError):
        return [], False


def _record(kind: str, row: dict[str, Any], text: str, *, score: float,
            evidence: Any = None) -> dict[str, Any]:
    return {
        "kind": kind,
        "record_id": str(row.get("id") or ""),
        "video_id": str(row.get("video_id") or ""),
        # 记忆出处（宪法 XI）：哪次勘查（investigation_id，缺则空）/证据指针/版本。
        "investigation_id": str(row.get("investigation_id") or ""),
        "t_start": float(row.get("t_start") or 0.0),
        "t_end": float(row.get("t_end") or 0.0),
        "text": text,
        "score": round(float(score), 6),
        "reason_zh": "词法命中",
        "reason_en": "lexical hit",
        # Retrieval hits are leads for further evidence acquisition, never claims.
        "candidate_only": True,
        "result_role": "candidate",
        "is_evidence": False,
        "can_cite": False,
        "identity_confirmed": False,
        "evidence": evidence,
    }


def _lexical(text: str, query: str) -> float:
    text_l = str(text or "").lower()
    q = str(query or "").lower()
    if not q or q not in text_l:
        return 0.0
    return 0.5 + min(0.5, 0.1 * text_l.count(q))


def _fingerprint(row: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(str(row.get("fingerprint_json") or "{}"))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _real_generation(value: Any) -> str:
    text = str(value or "").strip()
    return "" if not text or text.lower() in _INVALID_GENERATIONS or text.lower() == "none" else text


def _stale_generation(
    db: Any,
    *,
    tenant_id: str,
    user_id: str,
    row: dict[str, Any],
    cache: dict[str, str],
) -> bool:
    """Exclude stale or readiness-only generations; never promote ``ready`` to an id.

    A genuinely absent index retains the pre-043 lexical candidate behavior.  Once a
    current generation exists, both sides must be real and equal.  Lookup failure is
    unknown and fails closed for generation-bearing records.
    """
    video_id = str(row.get("video_id") or "")
    if video_id not in cache:
        try:
            cache[video_id] = memory_mod.current_index_version(
                db, tenant_id, user_id, video_id
            )
        except (sqlite3.OperationalError, TypeError):
            cache[video_id] = "unknown"
    current_text = str(cache[video_id] or "").strip()
    stored = str(row.get("index_version") or _fingerprint(row).get("index_version") or "").strip()
    if stored.lower() in _INVALID_GENERATIONS:
        return True
    if not current_text:
        return False
    current = _real_generation(current_text)
    if not current:
        return True
    return not _real_generation(stored) or stored != current


def _complete_unit_fingerprint(row: dict[str, Any]) -> dict[str, Any] | None:
    raw = _fingerprint(row)
    if not raw or fingerprint_mod.unknown_items(raw):
        return None
    value = fingerprint_mod.canonical(raw)
    if str(value.get("source_id") or "") != str(row.get("video_id") or ""):
        return None
    return value


def _valid_evidence_unit(row: dict[str, Any]) -> bool:
    try:
        validity = json.loads(str(row.get("validity_json") or "{}"))
    except (TypeError, ValueError):
        return False
    return isinstance(validity, dict) and validity.get("valid") is True


def _finite_vector(value: Any) -> list[float] | None:
    if value is None or isinstance(value, (str, bytes)):
        return None
    try:
        vector = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return None
    if not vector or not all(math.isfinite(item) for item in vector):
        return None
    return vector


def _embedder_score(embedder: Any, query: str, texts: Sequence[str]) -> list[float] | None:
    """可选语义重排；未知、零范数或异维向量一律退回词法。"""
    if embedder is None or not texts:
        return None
    try:
        vectors = list(embedder.embed_texts([query, *texts]))
    except Exception:  # noqa: BLE001 - 语义重排失败退回词法，但会被标 degraded
        return None
    if len(vectors) != len(texts) + 1:
        return None
    normalized = [_finite_vector(vector) for vector in vectors]
    if any(vector is None for vector in normalized):
        return None
    valid = [vector for vector in normalized if vector is not None]
    dimensions = {len(vector) for vector in valid}
    if len(dimensions) != 1:
        return None
    norms = [sum(item * item for item in vector) ** 0.5 for vector in valid]
    if any(not math.isfinite(norm) or norm <= 0.0 for norm in norms):
        return None
    qv = valid[0]

    def _cos(a: Sequence[float], b: Sequence[float], na: float, nb: float) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        return dot / (na * nb)

    scores = [
        round(_cos(qv, vector, norms[0], norm), 6)
        for vector, norm in zip(valid[1:], norms[1:], strict=True)
    ]
    return scores if all(math.isfinite(score) for score in scores) else None


def recall(db: Any, *, tenant_id: str, user_id: str, query: str,
           kinds: Sequence[str] | None = None, limit: int = 5,
           video_id: str = "", embedder: Any = None,
           settings: Any = None) -> dict[str, Any]:
    """跨视频检索；返回候选与理由，**不返回“没有”**。"""
    limit = max(1, min(int(limit or 5), 50))
    selected = [k for k in (kinds or KINDS) if k in KINDS]
    if not selected:
        return {"available": False, "reason_code": "unsupported_kind",
                "reason_zh": "不支持的记忆类型", "reason_en": "unsupported memory kind",
                "candidate_only": True, "result_role": "candidate", "results": [],
                "note_zh": _NOTE_ZH, "note_en": _NOTE_EN}
    q = str(query or "").strip()
    if not q:
        return {"available": True, "results": [], "count": 0,
                "reason_code": "empty_query",
                "reason_zh": "查询为空；没有检索，不能据此说“没有记忆”",
                "reason_en": "empty query; nothing was searched", "semantic_used": False,
                "candidate_only": True, "result_role": "candidate",
                "note_zh": _NOTE_ZH, "note_en": _NOTE_EN}

    if embedder is None and settings is not None:
        try:
            from ..retrieval.embeddings import get_embedder

            embedder = get_embedder(settings)
        except Exception:  # noqa: BLE001 - 编码器不可用就退回词法并声明降级
            embedder = None
    like = f"%{q}%"
    results: list[dict[str, Any]] = []
    unavailable: list[str] = []
    generation_cache: dict[str, str] = {}

    if "event" in selected:
        active_only, active_params = memory_mod.not_withdrawn_sql(
            table_alias="e", record_id_column="event_id", record_kind="event"
        )
        rows, query_ok = _query(db,
            "SELECT e.event_id AS id, e.video_id, e.investigation_id, e.t_start, e.t_end,"
            " e.action AS text,"
            " e.confidence, e.index_version, e.evidence_json FROM investigation_events e"
            " WHERE e.tenant_id = ? AND e.user_id = ? AND (? = '' OR e.video_id = ?)"
            " AND e.action LIKE ? AND e.retracted_at IS NULL"
            f" AND {active_only}",
            (tenant_id, user_id, video_id, video_id, like, *active_params))
        if not query_ok:
            unavailable.append("event")
        for row in rows:
            if _stale_generation(
                db, tenant_id=tenant_id, user_id=user_id, row=row, cache=generation_cache
            ):
                continue
            score = _lexical(row.get("text") or "", q)
            if score:
                results.append(_record("event", row, str(row.get("text") or ""),
                                       score=score,
                                       evidence={"confidence": row.get("confidence"),
                                                 "index_version": row.get("index_version")}))

    if "entity" in selected:
        active_only, active_params = memory_mod.not_withdrawn_sql(
            table_alias="e", record_id_column="entity_id", record_kind="entity"
        )
        rows, query_ok = _query(db,
            "SELECT entity_id AS id, video_id, first_t AS t_start, first_t AS t_end,"
            " cls, appearance_json FROM investigation_entities e"
            " WHERE e.tenant_id = ? AND e.user_id = ? AND (? = '' OR e.video_id = ?)"
            " AND (e.cls LIKE ? OR e.appearance_json LIKE ?) AND e.merged_into IS NULL"
            f" AND {active_only}",
            (tenant_id, user_id, video_id, video_id, like, like, *active_params))
        if not query_ok:
            unavailable.append("entity")
        for row in rows:
            text = f"{row.get('cls') or ''} {row.get('appearance_json') or ''}"
            score = _lexical(text, q)
            if score:
                results.append(_record("entity", row, text, score=score,
                                       evidence={"cls": row.get("cls")}))

    if "timeline" in selected:
        active_only, active_params = memory_mod.not_withdrawn_sql(
            table_alias="m", record_id_column="summary_id", record_kind="timeline"
        )
        rows, query_ok = _query(db,
            "SELECT summary_id AS id, video_id, t_start, t_end, content_zh, content_en,"
            " version, evidence_ids_json FROM memory_summaries m"
            " WHERE m.tenant_id = ? AND m.user_id = ? AND (? = '' OR m.video_id = ?)"
            " AND (m.content_zh LIKE ? OR m.content_en LIKE ?)"
            f" AND {active_only}",
            (tenant_id, user_id, video_id, video_id, like, like, *active_params))
        if not query_ok:
            unavailable.append("timeline")
        for row in rows:
            text = str(row.get("content_zh") or row.get("content_en") or "")
            score = _lexical(text, q)
            if score:
                results.append(_record("timeline", row, text, score=score,
                                       evidence={"version": row.get("version"),
                                                 "evidence_ids": row.get("evidence_ids_json")}))

    if "negative" in selected:
        active_only, active_params = memory_mod.not_withdrawn_sql(
            table_alias="n", record_id_column="finding_id", record_kind="negative"
        )
        rows, query_ok = _query(db,
            "SELECT finding_id AS id, video_id, t_start, t_end, subject, reason,"
            " index_version FROM negative_findings n"
            " WHERE n.tenant_id = ? AND n.user_id = ? AND (? = '' OR n.video_id = ?)"
            " AND (n.subject LIKE ? OR n.reason LIKE ?)"
            f" AND {active_only}",
            (tenant_id, user_id, video_id, video_id, like, like, *active_params))
        if not query_ok:
            unavailable.append("negative")
        for row in rows:
            if _stale_generation(
                db, tenant_id=tenant_id, user_id=user_id, row=row, cache=generation_cache
            ):
                continue
            text = f"{row.get('subject') or ''} {row.get('reason') or ''}"
            score = _lexical(text, q)
            if score:
                results.append(_record("negative", row, text, score=score,
                                       evidence={"index_version": row.get("index_version")}))

    if "evidence_unit" in selected:
        active_only, active_params = memory_mod.not_withdrawn_sql(
            table_alias="u", record_id_column="unit_id", record_kind="evidence_unit"
        )
        rows, query_ok = _query(db,
            "SELECT unit_id AS id, video_id, t_start, t_end, question_text, answer_json,"
            " validity_json, status, fingerprint_json FROM evidence_units u"
            " WHERE u.tenant_id = ? AND u.user_id = ? AND (? = '' OR u.video_id = ?)"
            " AND (u.question_text LIKE ? OR u.answer_json LIKE ?) AND u.status = 'match'"
            f" AND {active_only}",
            (tenant_id, user_id, video_id, video_id, like, like, *active_params))
        if not query_ok:
            unavailable.append("evidence_unit")
        for row in rows:
            fingerprint = _complete_unit_fingerprint(row)
            if fingerprint is None or not _valid_evidence_unit(row) or _stale_generation(
                db, tenant_id=tenant_id, user_id=user_id, row=row, cache=generation_cache
            ):
                continue
            text = f"{row.get('question_text') or ''} {row.get('answer_json') or ''}"
            score = _lexical(text, q)
            if score:
                results.append(_record(
                    "evidence_unit", row, text, score=score,
                    evidence={"status": row.get("status"),
                              "index_version": fingerprint["index_version"],
                              "fingerprint_complete": True,
                              "fingerprint": fingerprint},
                ))

    semantic = _embedder_score(embedder, q, [item["text"] for item in results])
    if semantic is not None:
        for item, score in zip(results, semantic, strict=True):
            item["lexical_score"] = item["score"]
            item["score"] = score
            item["reason_zh"] = "语义余弦重排"
            item["reason_en"] = "semantic cosine rerank"

    results.sort(key=lambda item: (-float(item["score"]), float(item["t_start"])))
    results = results[:limit]
    return {
        "available": True,
        "results": results,
        "count": len(results),
        "candidate_only": True,
        "result_role": "candidate",
        "is_evidence": False,
        "identity_confirmed": False,
        "kinds_queried": selected,
        "kinds_unavailable": unavailable,
        "semantic_used": semantic is not None,
        "degraded": None if semantic is not None else {
            "reason_code": "lexical_only",
            "message_zh": "未提供可用 embedder：仅词法召回（不是语义检索）",
            "message_en": "no usable embedder: lexical recall only, not semantic search"},
        "coverage_level": "indexed",
        "note_zh": _NOTE_ZH, "note_en": _NOTE_EN,
    }


__all__ = ["KINDS", "recall"]
