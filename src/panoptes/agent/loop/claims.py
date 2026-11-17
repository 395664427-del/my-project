"""Claim 版本、改判与 `as_of` 复现（033 T063 / FR-072、FR-095）。

三条纪律：

1. **只增不改**：版本不改写旧 claim；`revise` 产生新 claim（`revision+1`）并把旧
   claim 标 `superseded_by`，旧记录原样留在历史里。
2. **改判必须带依据**：`correction()` 强制 `basis_evidence` 非空；只有理由没有证据
   不允许。
3. **`as_of` 可复现**：`ClaimHistory` 保存每次提交的时间与快照；`answers_at(t)` 返回
   该时刻仍然有效的 claim（按 `supersedes` 链排除被推翻者），不依赖当前内存状态。

本模块是库层：不写 DB、不调用模型；持久化由调用方决定（当前勘查 state 仍用
`findings` 列表，扩 schema 是后续任务）。
"""

from __future__ import annotations

import copy
import hashlib
import time
from typing import Any, Iterable, Mapping

from . import triplet
from .transitions import build_claim


class ClaimError(ValueError):
    """claim 版本/改判/时间查询的非法输入。"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _claim_id(value: Any) -> str:
    cid = str(value or "").strip()
    if not cid:
        raise ClaimError("claim_id 不能为空")
    return cid


def revise(old: Mapping[str, Any], *, statement_zh: str, statement_en: str,
           t_start: float, t_end: float, evidence: Iterable[Mapping[str, Any]],
           status: str = "unreviewed", confidence: str = "medium",
           as_of: str = "",
           frames: Mapping[str, Any] | None = None,
           measurement: Mapping[str, Any] | None = None,
           model_quotes: Iterable[str] | None = None,
           coverage: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """旧 claim → 新 revision；旧记录标 `superseded_by`（原地副本，不改历史对象）。

    证据三元组（033 FR-095）：新版本默认**继承**旧 claim 的三元组（帧区间、测量、
    原话描述的是同一段证据）；要改测量/原话必须显式传入，不允许"改判时顺手换口径"。
    旧 claim 是旧格式（无三元组）时，新版本标 `legacy=True`——`revise` 不能把一条
    没有三元组的旧结论"洗白"成可进正文的新结论。
    """
    old_id = _claim_id(old.get("claim_id"))
    revision = int(old.get("revision") or 1) + 1
    inherited: dict[str, Any] = {key: old[key] for key in
                                 ("frames", "measurement", "model_quotes", "coverage")
                                 if key in old}
    if frames is not None:
        inherited["frames"] = dict(frames)
    if measurement is not None:
        inherited["measurement"] = dict(measurement)
    if model_quotes is not None:
        inherited["model_quotes"] = [str(item) for item in model_quotes]
    if coverage is not None:
        inherited["coverage"] = dict(coverage)
    newer = build_claim(
        statement_zh=statement_zh, statement_en=statement_en,
        t_start=t_start, t_end=t_end, evidence=[dict(item) for item in evidence],
        kind=str(old.get("kind") or "conclusion"), status=status,
        confidence=confidence, claim_id=old_id + f"_r{revision}",
        frames=inherited.get("frames"), measurement=inherited.get("measurement"),
        model_quotes=inherited.get("model_quotes"), coverage=inherited.get("coverage"))
    if triplet.is_legacy(old) and "measurement" not in inherited:
        # 旧结论没有三元组，修订版也不能凭空获得证据等级。
        newer["legacy"] = True
    newer["revision"] = revision
    newer["supersedes"] = [old_id]
    newer["as_of"] = as_of or _now()
    superseded = dict(old)
    superseded["revision"] = int(old.get("revision") or 1)
    superseded["superseded_by"] = newer["claim_id"]
    superseded["superseded_at"] = newer["as_of"]
    # 调用方拿到二元组：新 claim 与“旧 claim 的封存副本”。
    return {"claim": newer, "superseded": superseded}


def correction(old: Mapping[str, Any], new: Mapping[str, Any], *,
               reason_zh: str, reason_en: str,
               basis_evidence: Iterable[Mapping[str, Any]],
               at: str = "") -> dict[str, Any]:
    """生成一条 `corrections[]`（旧 → 新），强制带依据。"""
    basis = [dict(item) for item in basis_evidence]
    if not basis:
        raise ClaimError("改判必须带 basis_evidence（只有理由不算依据）")
    if not str(reason_zh).strip() or not str(reason_en).strip():
        raise ClaimError("改判理由必须双语")
    seed = f"{old.get('claim_id')}|{new.get('claim_id')}|{at or _now()}"
    return {
        "correction_id": "corr_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12],
        "at": at or _now(),
        "from_claim_ids": [_claim_id(old.get("claim_id"))],
        "to_claim_id": _claim_id(new.get("claim_id")),
        "reason_zh": str(reason_zh)[:300],
        "reason_en": str(reason_en)[:300],
        "basis_evidence": basis,
    }


class ClaimHistory:
    """append-only 的 claim 历史；`answers_at` 返回某时刻的有效集合。"""

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []

    def __len__(self) -> int:
        return len(self._records)

    def add(self, claim: Mapping[str, Any], *, at: str = "") -> dict[str, Any]:
        record = copy.deepcopy(dict(claim))
        record.setdefault("revision", 1)
        record.setdefault("as_of", at or _now())
        record["recorded_at"] = at or record["as_of"]
        self._records.append(record)
        return copy.deepcopy(record)

    def all(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._records)

    @staticmethod
    def _heads(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        visible = list(records)
        superseded = {sid for item in visible for sid in item.get("supersedes") or []}
        # The legacy revise() API stores a sealed copy of the old id after the new
        # revision.  Keep the first immutable body while still excluding that id from
        # the head set; no historical object is rewritten in place.
        heads: dict[str, dict[str, Any]] = {}
        for item in visible:
            claim_id = str(item.get("claim_id") or "")
            if claim_id not in superseded:
                heads[claim_id] = copy.deepcopy(dict(item))
        return list(heads.values())

    @staticmethod
    def _accessible(claim: Mapping[str, Any]) -> bool:
        if claim.get("accessible") is False or claim.get("withdrawn") is True:
            return False
        if str(claim.get("lifecycle_state") or claim.get("status") or "active") in {
            "withdrawn", "stale", "superseded",
        }:
            return False
        if "body_eligible" in claim and claim.get("body_eligible") is False:
            return False
        return all(citation.get("accessible", True) is not False
                   for citation in claim.get("citations") or [])

    def active(self) -> list[dict[str, Any]]:
        """当前可进入回答的 claim；撤回头保留在历史快照而非答案中。"""
        return [item for item in self._heads(self._records) if self._accessible(item)]

    def accessible_snapshot(self, as_of: str) -> dict[str, Any]:
        """Return visible heads with access/staleness facts, never rewriting history.

        A withdrawn head remains visible to auditors with ``accessible=False`` but is
        excluded by :meth:`answers_at`.  Superseded ids are reported explicitly so a
        report/instance family can explain why its pinned Claim is stale.
        """
        cutoff = str(as_of or "").strip()
        if not cutoff:
            raise ClaimError("as_of 不能为空")
        visible = [item for item in self._records
                   if str(item.get("recorded_at") or item.get("as_of") or "") <= cutoff]
        superseded = list(dict.fromkeys(
            str(sid) for item in visible for sid in item.get("supersedes") or []
        ))
        claims = []
        for item in self._heads(visible):
            item["accessible"] = self._accessible(item)
            claims.append(item)
        return {
            "as_of": cutoff,
            "claims": claims,
            "stale_claim_ids": superseded,
        }

    def answers_at(self, as_of: str) -> list[dict[str, Any]]:
        """`as_of` 可访问回答；历史修订、撤回与不可访问引用均 fail closed。"""
        return [item for item in self.accessible_snapshot(as_of)["claims"]
                if item["accessible"]]


__all__ = ["ClaimError", "ClaimHistory", "correction", "revise"]
