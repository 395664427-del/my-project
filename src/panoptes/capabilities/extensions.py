"""扩展注册（011 FR-065）。

只登记**元数据**：算法/规则/报告片段/UI 组件的 id、版本、入口模块与评测状态。
平台不动态导入用户提交的任意代码；启用扩展仍需部署方把模块安装进镜像，
并经过 contract/eval 门禁。这样“可注册”不等于“可执行任意代码”。
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..platform.db import Database, now_iso

KINDS = ("algorithm", "rule", "report_snippet", "ui_component")

#: 029 research R10：四类 extendion 在统一契约里的归宿。
#: 前三类属于"工具 / 口径 / 编排"，必须能指到某个 pack 字段；UI 组件不并入 pack。
KIND_TARGETS = {
    "algorithm": "pack.tools[]",
    "rule": "pack.thresholds | pack.measure_criteria",
    "report_snippet": "workflow_pack.report",
    "ui_component": "",
}
KIND_NEEDS_PACK = ("algorithm", "rule", "report_snippet")
MATURITY = ("draft", "shadow", "assisted", "auto")
_ENTRY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


class ExtensionError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def register(db: Database, *, tenant_id: str, extension_id: str, kind: str,
             name_zh: str, name_en: str, version: str, entrypoint: str,
             maturity: str = "draft", evaluation: dict | None = None,
             enabled: bool = True, superseded_by: str = "") -> dict:
    if kind not in KINDS:
        raise ExtensionError("invalid_input", f"kind={kind}")
    if maturity not in MATURITY:
        raise ExtensionError("invalid_input", f"maturity={maturity}")
    if not name_zh.strip() or not name_en.strip():
        raise ExtensionError("bilingual_missing", "name_zh/name_en")
    if not _ENTRY_RE.match(entrypoint or "") or not entrypoint.startswith("panoptes."):
        raise ExtensionError("invalid_input",
                             "entrypoint must be a panoptes.* dotted module path")
    if maturity == "auto" and not (evaluation or {}).get("baseline"):
        raise ExtensionError("pack_eval_required", "auto requires an evaluation baseline")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO extension_registrations (extension_id, tenant_id, kind, name_zh,"
            " name_en, version, entrypoint, enabled, maturity, evaluation_json, created_at,"
            " superseded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (extension_id, tenant_id, kind, name_zh, name_en, version, entrypoint,
             1 if enabled else 0, maturity, json.dumps(evaluation or {}, ensure_ascii=False),
             now_iso(), superseded_by or None),
        )
    item = get(db, tenant_id, extension_id) or {}
    # 029：前三类必须能指到契约字段；缺失只警告不拒绝（保持既有注册行为可用）。
    if kind in KIND_NEEDS_PACK and not (superseded_by or "").strip():
        item["warning"] = "pack_link_required"
        item["pack_field"] = KIND_TARGETS.get(kind, "")
    return item


def deprecated_response() -> dict:
    """给旧注册入口的结构化迁移说明（FR-006 / research R10）。"""
    return {
        "deprecated": True,
        "entry": "capabilities.extensions.register",
        "kind_targets": dict(KIND_TARGETS),
        "migration_zh": "算法迁入 pack.tools[]（须标 layer），规则迁入 thresholds/measure_criteria，"
                        "报告片段迁入 workflow 包；UI 组件保留在本表",
        "migration_en": "Move algorithms into pack.tools[] (with layer), rules into thresholds, "
                        "report snippets into workflow packs; UI components stay in this table",
    }


def get(db: Database, tenant_id: str, extension_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM extension_registrations WHERE extension_id = ? AND tenant_id = ?",
        (extension_id, tenant_id))
    if not row:
        return None
    data = dict(row)
    data["enabled"] = bool(data.get("enabled"))
    data["evaluation"] = json.loads(data.pop("evaluation_json") or "{}")
    return data


def list_extensions(db: Database, tenant_id: str, *, kind: str = "",
                    enabled_only: bool = False) -> list[dict]:
    clauses = ["tenant_id = ?"]
    params: list[Any] = [tenant_id]
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if enabled_only:
        clauses.append("enabled = 1")
    rows = db.query(
        f"SELECT extension_id FROM extension_registrations WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC",
        tuple(params))
    return [item for row in rows
            if (item := get(db, tenant_id, dict(row)["extension_id"])) is not None]


def set_enabled(db: Database, tenant_id: str, extension_id: str, enabled: bool) -> dict:
    if not get(db, tenant_id, extension_id):
        raise ExtensionError("not_found", extension_id)
    with db.tx() as cur:
        cur.execute(
            "UPDATE extension_registrations SET enabled = ?"
            " WHERE extension_id = ? AND tenant_id = ?",
            (1 if enabled else 0, extension_id, tenant_id))
    item = get(db, tenant_id, extension_id)
    assert item is not None
    return item
