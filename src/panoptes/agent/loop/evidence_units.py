"""问题级证据单元（033 T151 / FR-117 / SC-030 / 宪法 XI）。

同一问题重复提问时，先查这里；写入幂等，**缺出处不得落库**。

设计（与 `contracts/evidence-unit.json` 对齐）：

- 一个单元 = 一个问题 + 一个时间窗 + 一种取证方法 + 一组证据帧 + 一条回答；
- `status` 三态：`match`（可直接复用）/ `mismatch`（与当前问题不匹配）/ `stale`
  （索引/模型/内容/判据变了 → 失效，必须重取）；
- `idempotency_key` 由 `(question.hash, window, method, fingerprint, version)` 决定，
  同键只写一次（不覆盖旧结论，避免悄悄改历史）；
- `provenance` 必须带 `investigation_id` 与证据 id；缺出处直接拒绝。

本模块**不决定要不要复用**：它只回答"有没有一个仍然有效、问题相同的单元"。
复用决策留在执行层，并且必须把复用的单元 id 写进轨迹（FR-117）。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from ...evidence import memory as memory_guard
from . import fingerprint as fingerprint_mod

#: 契约版本（改结构必须同时改 `contracts/evidence-unit.json`）。
VERSION = 1
#: 单元 id 前缀。
UNIT_PREFIX = "eu_"
#: 三态。
STATUSES: tuple[str, ...] = ("match", "mismatch", "stale")
#: 回答类型（与契约枚举一致）。
ANSWER_KINDS: tuple[str, ...] = ("count", "duration", "presence", "text",
                                  "description", "report")
#: 问题归一化：去掉空白、标点与大小写差异，只保留语义字符。
_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[，。！？、；：,.!?;:\"'“”‘’（）()\[\]{}]")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_question(text: str) -> str:
    """问题归一化（同义提问命中同一单元的前提）：小写、去标点、压缩空白。"""
    value = _PUNCT_RE.sub("", str(text or "")).lower()
    return _WS_RE.sub(" ", value).strip()


def question_hash(text: str) -> str:
    return hashlib.sha256(normalize_question(text).encode("utf-8")).hexdigest()[:16]


def idempotency_key(*, question_hash_value: str, t_start: float, t_end: float,
                    method: str, fingerprint: Mapping[str, Any] | None = None,
                    version: int = VERSION,
                    acceptance_policy_ref: str | None = None) -> str:
    """同 (问题, 窗口, 方法, 验收政策, 指纹, 版本) 只写一次。"""
    payload = {
        "question": str(question_hash_value),
        "window": [round(float(t_start), 3), round(float(t_end), 3)],
        "method": str(method),
        "fingerprint": {str(k): str(v) for k, v in (fingerprint or {}).items()},
        "version": int(version),
        **({"acceptance_policy_ref": str(acceptance_policy_ref)}
           if acceptance_policy_ref is not None else {}),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return "eu_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_unit(unit: Mapping[str, Any]) -> None:
    """结构校验（与 JSON Schema 同口径；失败抛 `ValueError`）。"""
    _require(bool(str(unit.get("unit_id") or "").startswith(UNIT_PREFIX)),
             "unit_id 必须以 eu_ 开头")
    question = unit.get("question") or {}
    _require(bool(str(question.get("text") or "").strip()), "question.text 必填")
    _require(str(question.get("lang")) in ("zh", "en"), "question.lang 必须是 zh/en")
    _require(len(str(question.get("hash") or "")) >= 8, "question.hash 至少 8 位")
    window = unit.get("window") or {}
    t0, t1 = float(window.get("t_start", -1)), float(window.get("t_end", -1))
    _require(t0 >= 0 and t1 > t0, "window 必须满足 0 <= t_start < t_end")
    _require(bool(str(unit.get("parent_segment_id") or "").strip()),
             "parent_segment_id 必填（必须挂在粗分段上）")
    _require(bool(str(unit.get("method") or "").strip()), "method 必填")
    validity = unit.get("validity") or {}
    _require(isinstance(validity.get("valid"), bool), "validity.valid 必须是布尔")
    if validity.get("valid") is False:
        _require(bool(str(validity.get("reason") or "").strip()),
                 "validity.valid=false 时必须给 reason")
    _require(str(unit.get("status")) in STATUSES, f"status 必须是 {STATUSES}")
    frames = unit.get("evidence_frames") or []
    _require(isinstance(frames, list) and frames, "evidence_frames 至少一帧")
    for frame in frames:
        _require(isinstance(frame, Mapping) and "t" in frame and "ref" in frame,
                 "evidence_frames 每项必须含 t/ref")
        _require(bool(str(frame.get("ref") or "").strip()), "证据帧 ref 不得为空")
    answer = unit.get("answer") or {}
    _require(str(answer.get("kind")) in ANSWER_KINDS, f"answer.kind 必须是 {ANSWER_KINDS}")
    _require(bool(str(answer.get("zh") or "")) or bool(str(answer.get("en") or "")),
             "answer 至少一种语言有文本")
    _require(int(unit.get("version") or 0) >= 1, "version 必须是 >=1 的整数")
    provenance = unit.get("provenance") or {}
    _require(bool(str(provenance.get("investigation_id") or "").strip()),
             "provenance.investigation_id 必填（缺出处不得落库）")
    evidence_ids = provenance.get("evidence_ids")
    _require(isinstance(evidence_ids, list) and evidence_ids,
             "provenance.evidence_ids 至少一个（缺出处不得落库）")


def build_unit(*, unit_id: str, question: str, lang: str, t_start: float, t_end: float,
               parent_segment_id: str, method: str, valid: bool, reason: str,
               status: str, evidence_frames: Sequence[Mapping[str, Any]],
               answer_zh: str, answer_en: str, answer_kind: str,
               investigation_id: str, evidence_ids: Sequence[str],
               fingerprint: Mapping[str, Any] | None = None,
               run_id: str = "", version: int = VERSION,
               acceptance_policy_ref: str | None = None,
               approval_status: str | None = None,
               withdrawn: bool = False) -> dict[str, Any]:
    """构造并校验一个单元（写入前的唯一入口）。"""
    qhash = question_hash(question)
    unit = {
        "unit_id": str(unit_id),
        "question": {"text": str(question)[:2000], "lang": "en" if lang == "en" else "zh",
                     "hash": qhash},
        "window": {"t_start": round(float(t_start), 3), "t_end": round(float(t_end), 3)},
        "parent_segment_id": str(parent_segment_id),
        "method": str(method),
        "validity": {"valid": bool(valid), "reason": str(reason or "")},
        "status": str(status),
        "evidence_frames": [{"t": round(float(item["t"]), 3), "ref": str(item["ref"])}
                            for item in evidence_frames],
        "answer": {"zh": str(answer_zh or ""), "en": str(answer_en or ""),
                   "kind": str(answer_kind)},
        "version": int(version),
        "fingerprint": {
            str(k): (v if isinstance(v, Mapping) else str(v))
            for k, v in (fingerprint or {}).items()
        },
        "provenance": {
            "investigation_id": str(investigation_id),
            "run_id": str(run_id or ""),
            "evidence_ids": [str(item) for item in evidence_ids],
            **({"acceptance_policy_ref": str(acceptance_policy_ref)}
               if acceptance_policy_ref is not None else {}),
            **({"approval_status": str(approval_status)}
               if approval_status is not None else {}),
            **({"withdrawn": True} if withdrawn else {}),
        },
        "created_at": _now(),
        "updated_at": _now(),
    }
    unit["idempotency_key"] = idempotency_key(
        question_hash_value=qhash, t_start=t_start, t_end=t_end, method=method,
        fingerprint=fingerprint, version=version,
        acceptance_policy_ref=acceptance_policy_ref)
    validate_unit(unit)
    return unit


def _row_to_unit(row: Mapping[str, Any]) -> dict[str, Any]:
    provenance = json.loads(row["provenance_json"] or "{}")
    unit = {
        "unit_id": row["unit_id"],
        "question": {"text": row["question_text"], "lang": row["lang"],
                     "hash": row["question_hash"]},
        "window": {"t_start": float(row["t_start"]), "t_end": float(row["t_end"])},
        "parent_segment_id": row["parent_segment_id"],
        "method": row["method"],
        "validity": json.loads(row["validity_json"] or "{}"),
        "status": row["status"],
        "evidence_frames": json.loads(row["evidence_json"] or "[]"),
        "answer": json.loads(row["answer_json"] or "{}"),
        "version": int(row["version"]),
        "provenance": provenance,
        "fingerprint": json.loads(row["fingerprint_json"] or "{}"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    for name in ("acceptance_policy_ref", "approval_status", "withdrawn"):
        if name in provenance:
            unit[name] = provenance[name]
    return unit


def store(db: Any, unit: Mapping[str, Any], *, tenant_id: str, user_id: str,
          video_id: str) -> dict[str, Any]:
    """幂等写入；同键已存在时不覆盖，返回 `stored=False` 与原因。"""
    unit = dict(unit)
    provenance = dict(unit.get("provenance") or {})
    for name in ("acceptance_policy_ref", "approval_status", "withdrawn"):
        if name in unit:
            provenance[name] = unit[name]
    unit["provenance"] = provenance
    validate_unit(unit)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO evidence_units (unit_id, tenant_id, user_id, video_id,"
            " question_hash, question_text, lang, t_start, t_end, parent_segment_id,"
            " method, validity_json, status, evidence_json, answer_json,"
            " idempotency_key, version, provenance_json, fingerprint_json,"
            " created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT DO NOTHING",
            (unit["unit_id"], tenant_id, user_id, video_id,
             unit["question"]["hash"], unit["question"]["text"], unit["question"]["lang"],
             float(unit["window"]["t_start"]), float(unit["window"]["t_end"]),
             unit["parent_segment_id"], unit["method"],
             json.dumps(unit["validity"], ensure_ascii=False), unit["status"],
             json.dumps(unit["evidence_frames"], ensure_ascii=False),
             json.dumps(unit["answer"], ensure_ascii=False), unit["idempotency_key"],
             int(unit["version"]), json.dumps(unit["provenance"], ensure_ascii=False),
             json.dumps(unit.get("fingerprint") or {}, ensure_ascii=False),
             unit["created_at"], unit["updated_at"]),
        )
        inserted = int(getattr(cur, "rowcount", 1) or 0)
    return {"ok": True, "stored": inserted > 0, "unit_id": unit["unit_id"],
            "idempotency_key": unit["idempotency_key"],
            "reason": "" if inserted > 0 else "duplicate"}


def _lookup_candidate(
    db: Any,
    unit: dict[str, Any],
    *,
    t_start: float | None,
    t_end: float | None,
    method: str,
    fingerprint: Mapping[str, Any] | None,
    acceptance_policy_ref: str | None,
    tenant_id: str,
    user_id: str,
) -> dict[str, Any]:
    if method and str(unit["method"]) != str(method):
        return {"unit": unit, "status": "mismatch",
                "reason": f"method mismatch: {unit['method']} != {method}"}
    if t_start is not None or t_end is not None:
        if t_start is None or t_end is None:
            return {"unit": unit, "status": "mismatch", "reason": "window_incomplete"}
        window = unit["window"]
        if (round(float(window["t_start"]), 3) != round(float(t_start), 3)
                or round(float(window["t_end"]), 3) != round(float(t_end), 3)):
            return {"unit": unit, "status": "mismatch", "reason": "window_mismatch"}
    provenance = unit.get("provenance") or {}
    if unit.get("withdrawn") or provenance.get("withdrawn"):
        return {"unit": unit, "status": "stale", "reason": "evidence_unit_withdrawn"}
    partition = unit.get("coverage_partition", provenance.get("coverage_partition"))
    evidence_level = unit.get("evidence_level", provenance.get("evidence_level"))
    if partition == "indexed" or evidence_level == "indexed_only":
        return {"unit": unit, "status": "stale", "reason": "indexed_only_not_reusable"}
    if acceptance_policy_ref is not None:
        accepted = unit.get(
            "acceptance_policy_ref", provenance.get("acceptance_policy_ref")
        )
        if accepted != acceptance_policy_ref:
            return {"unit": unit, "status": "stale",
                    "reason": "acceptance_policy_changed"}
    if unit["status"] != "match" or (unit.get("validity") or {}).get("valid") is False:
        return {"unit": unit, "status": "stale", "reason": "unit is not match"}

    stored_fp = unit.get("fingerprint") or {}
    unknown = tuple(dict.fromkeys((
        *fingerprint_mod.unknown_items(stored_fp),
        *fingerprint_mod.unknown_items(fingerprint),
    )))
    if unknown:
        # Legacy/incomplete rows are read-only migration evidence, never rewrite
        # their status during lookup and never promote them to a match.
        return {"unit": unit, "status": "stale", "reason": "fingerprint_incomplete",
                "changed_items": list(unknown)}
    changed = fingerprint_mod.fingerprint_changes(stored_fp, fingerprint)
    if changed:
        mark_stale(db, unit["unit_id"], tenant_id=tenant_id, user_id=user_id,
                   reason="fingerprint_changed")
        return {"unit": unit, "status": "stale", "reason": "fingerprint_changed",
                "changed_items": list(changed)}
    approval = unit.get("approval_status", provenance.get("approval_status"))
    if approval != "approved":
        return {"unit": unit, "status": "stale", "reason": "memory_not_approved"}
    return {"unit": unit, "status": "match", "reason": ""}


def lookup(db: Any, *, tenant_id: str, user_id: str, video_id: str, question: str,
           t_start: float | None = None, t_end: float | None = None,
           method: str = "", fingerprint: Mapping[str, Any] | None = None,
           acceptance_policy_ref: str | None = None
           ) -> dict[str, Any] | None:
    """Return a strict reusable unit or a mismatch/stale reason.

    Question, exact window and method scope, acceptance policy, approval, all seven
    T091 fingerprint items and the shared withdrawal predicate are fail-closed.
    Withdrawn rows are filtered in SQL before any answer payload is returned.
    """
    qhash = question_hash(question)
    active_only, active_params = memory_guard.not_withdrawn_sql(
        table_alias="u", record_id_column="unit_id", record_kind="evidence_unit"
    )
    rows = db.query(
        "SELECT u.* FROM evidence_units u WHERE u.tenant_id = ? AND u.user_id = ?"
        " AND u.video_id = ? AND u.question_hash = ?"
        f" AND {active_only} ORDER BY u.created_at DESC, u.unit_id DESC LIMIT 200",
        (tenant_id, user_id, video_id, qhash, *active_params),
    )
    first_failure: dict[str, Any] | None = None
    for row in rows:
        unit = _row_to_unit(row)
        result = _lookup_candidate(
            db,
            unit,
            t_start=t_start,
            t_end=t_end,
            method=method,
            fingerprint=fingerprint,
            acceptance_policy_ref=acceptance_policy_ref,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        if result["status"] == "match":
            return result
        if first_failure is None or (
            first_failure["status"] == "mismatch" and result["status"] == "stale"
        ):
            first_failure = result
    return first_failure


def mark_stale(db: Any, unit_id: str, *, tenant_id: str, user_id: str,
               reason: str = "") -> bool:
    with db.tx() as cur:
        cur.execute(
            "UPDATE evidence_units SET status = 'stale', updated_at = ?,"
            " validity_json = ? WHERE unit_id = ? AND tenant_id = ? AND user_id = ?",
            (_now(), json.dumps({"valid": False, "reason": str(reason or "stale")},
                                ensure_ascii=False), unit_id, tenant_id, user_id),
        )
    return True


def count(db: Any, *, tenant_id: str, user_id: str, video_id: str = "") -> int:
    if video_id:
        row = db.one(
            "SELECT COUNT(*) AS n FROM evidence_units WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ?", (tenant_id, user_id, video_id))
    else:
        row = db.one("SELECT COUNT(*) AS n FROM evidence_units WHERE tenant_id = ?"
                     " AND user_id = ?", (tenant_id, user_id))
    return int(row["n"] or 0) if row else 0


__all__ = [
    "ANSWER_KINDS",
    "STATUSES",
    "UNIT_PREFIX",
    "VERSION",
    "build_unit",
    "count",
    "idempotency_key",
    "lookup",
    "mark_stale",
    "normalize_question",
    "question_hash",
    "store",
    "validate_unit",
]
