"""Playbook 持久化（030 T062 / FR-037）。

**只做持久化，不做业务规则**：发布门禁、角色、If-Match 乐观锁判定、lint/校验
都在 API 层与 `agent/playbook/validate.py`；本模块只保证「写进去的是什么、
读出来还是什么」，并且每条查询都带 `tenant_id`（FR-037 租户隔离）。

分层约束（避免 `agent/` ↔ `platform/` 的 import 环）：
- 本模块**不 import `platform/` 的运行时模块**，只用鸭子类型（`_DB` Protocol）接收
  `Database`；表名/方言探测都走它已有的 `query/one/tx` 三个方法。
- 唯一例外是平台统一时间戳 `now_iso()`：在 `_now()` 里**惰性导入**，模块加载时
  不建立依赖边，同时保证时间格式与全平台一致。

表由 V21 迁移建立（`platform/migrations.py`）；未迁移时 `available(db)` 返回 False，
写入/读取会抛 `StoreUnavailable`（由 API 映射 503，不静默降级）。
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any, Protocol

#: V21 中本模块读写的表（`available()` 用它做就绪探测）。
SCHEMA_TABLES = ("playbook_versions", "playbook_live", "playbook_audit")

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_CLAIM_LEVELS = ("confirmed", "suspected", "observation")
_STATUSES = ("draft", "shadow", "published", "rolled_back", "archived")
_MATURITIES = ("draft", "shadow", "assisted", "auto")


class _DB(Protocol):
    """`platform.db.Database` 的结构子集（鸭子类型，避免分层倒置）。"""

    dialect: str

    def query(self, sql: str, params: tuple = ()) -> list[Any]: ...

    def one(self, sql: str, params: tuple = ()) -> Any | None: ...

    def tx(self) -> Any: ...


class StoreError(ValueError):
    """Store 的基异常；`code` 供 API 层映射错误码。"""

    def __init__(self, code: str, detail_zh: str = "", detail_en: str = "") -> None:
        self.code = code
        self.detail_zh = detail_zh or code
        self.detail_en = detail_en or self.detail_zh
        super().__init__(self.detail_zh)


class StoreConflict(StoreError):
    """状态/唯一键冲突（重复版本、版本不存在、IR 非法）。"""

    def __init__(self, code: str, detail_zh: str = "", detail_en: str = "",
                 **details: Any) -> None:
        super().__init__(code, detail_zh, detail_en)
        self.details = details


class StoreUnavailable(StoreError):
    """V21 未迁移 / 表不存在；调用方应回退「未持久化」或返回 503。"""

    def __init__(self, detail_zh: str = "Playbook 存储尚未迁移（V21）",
                 detail_en: str = "Playbook storage is not migrated (V21)") -> None:
        super().__init__("db_unavailable", detail_zh, detail_en)


# ---------------------------------------------------------------------------
# 方言/时间/序列化小工具
# ---------------------------------------------------------------------------


def _now() -> str:
    """平台统一时间戳；惰性导入避免 `agent → platform` 的模块级依赖。"""
    from ...platform.db import now_iso  # noqa: PLC0415 （见模块说明）

    return now_iso()


def _new_id() -> str:
    """主键：`pbr_` + uuid4 hex（不依赖数据库自增，SQLite/PG 同构）。"""
    return f"pbr_{uuid.uuid4().hex}"


def _as_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _json_text(value: Any, default: dict | list) -> str:
    """把入参规整成 TEXT 列：dict/list → 紧凑 JSON；空 → 默认；其它字符串 → 原文。"""
    if value is None:
        return json.dumps(default, ensure_ascii=False)
    if isinstance(value, (dict, list)):
        return _canonical(value)
    text = str(value).strip()
    if not text:
        return json.dumps(default, ensure_ascii=False)
    parsed = _loads(text, None)
    if isinstance(parsed, (dict, list)):
        return _canonical(parsed)
    # 非 JSON 的单语种说明：保留原文，不伪造另一种语言（宪法原则 IV 的诚实面）。
    return _canonical({"zh": text})


def _hash_json(value: Any) -> str:
    if value is None or value == "":
        return ""
    payload = value if isinstance(value, (dict, list)) else _loads(str(value), value)
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _layout_hash(ui: Any) -> str:
    if not ui:
        return ""
    return hashlib.sha256(_canonical(ui).encode("utf-8")).hexdigest()


def _is_schema_missing(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "no such table" in text
        or "undefinedtable" in text
        or "does not exist" in text and "relation" in text
    )


def _guard(exc: Exception) -> None:
    """把「表不存在」翻译成 `StoreUnavailable`；其它 DB 错误原样抛出。"""
    if _is_schema_missing(exc):
        raise StoreUnavailable() from exc


def _query(db: _DB, sql: str, params: tuple = ()) -> list[Any]:
    try:
        return db.query(sql, params)
    except Exception as exc:  # noqa: BLE001 （只翻译缺表；其余保持原异常）
        _guard(exc)
        raise


def _one(db: _DB, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    try:
        return _as_dict(db.one(sql, params))
    except Exception as exc:  # noqa: BLE001
        _guard(exc)
        raise


def available(db: _DB) -> bool:
    """V21 的 Playbook 表是否就绪；只返回布林，不吞业务错误。"""
    try:
        if db.dialect == "sqlite":
            row = db.one(
                "SELECT COUNT(*) AS n FROM sqlite_master"
                " WHERE type = 'table' AND name IN ('playbook_versions','playbook_live')"
            )
        else:
            row = db.one(
                "SELECT COUNT(*) AS n FROM information_schema.tables"
                " WHERE table_name IN ('playbook_versions','playbook_live')"
            )
        return int((_as_dict(row) or {}).get("n") or 0) == 2
    except Exception:  # noqa: BLE001 （探测函数不抛错，交给调用方降级）
        return False


# ---------------------------------------------------------------------------
# 读：版本 / 发布指针 / 流程聚合
# ---------------------------------------------------------------------------

_LIST_COLUMNS = (
    "tenant_id, flow_id, version, pack_id, pack_version, semantic_hash, layout_hash,"
    " status, maturity, claim_ceiling, based_on_version, created_by, created_at,"
    " published_at, archived_at, changelog_json, review_json"
)


def _list_item(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["changelog"] = _loads(data.get("changelog_json"), {})
    data["review"] = _loads(data.get("review_json"), {})
    return data


def _version_item(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["ir"] = _loads(data.get("ir_json"), {})
    data["ui"] = _loads(data.get("ui_json"), {})
    data["changelog"] = _loads(data.get("changelog_json"), {})
    data["review"] = _loads(data.get("review_json"), {})
    return data


def list_versions(db: _DB, tenant_id: str, flow_id: str) -> list[dict]:
    """版本列表（新→旧）。不返回 `ir_json`：列表页不需要搬整份 IR。"""
    rows = _query(
        db,
        f"SELECT {_LIST_COLUMNS} FROM playbook_versions"
        " WHERE tenant_id = ? AND flow_id = ?"
        " ORDER BY created_at DESC, version DESC",
        (tenant_id, flow_id),
    )
    return [_list_item(row) for row in rows]


def _select_version(db: _DB, tenant_id: str, flow_id: str,
                    version: str) -> dict[str, Any] | None:
    return _one(
        db,
        "SELECT * FROM playbook_versions"
        " WHERE tenant_id = ? AND flow_id = ? AND version = ?",
        (tenant_id, flow_id, version),
    )


def get_live(db: _DB, tenant_id: str, flow_id: str) -> dict | None:
    """发布指针；没有行返回 None（不是空壳 dict）。"""
    return _one(
        db,
        "SELECT * FROM playbook_live WHERE tenant_id = ? AND flow_id = ?",
        (tenant_id, flow_id),
    )


def get_version(db: _DB, tenant_id: str, flow_id: str, version: str = "") -> dict | None:
    """读取单个版本（跨租户/不存在返回 None，由 API 转同形 404）。

    `version=""`：先跟 `playbook_live.published_version`；没有 live 指针
    （或指针指向的行缺失）时回退到最新一行。
    """
    if version:
        row = _select_version(db, tenant_id, flow_id, version)
        return _version_item(row) if row else None
    live = get_live(db, tenant_id, flow_id)
    published = str((live or {}).get("published_version") or "")
    if published:
        row = _select_version(db, tenant_id, flow_id, published)
        if row:
            return _version_item(row)
    latest = _one(
        db,
        "SELECT * FROM playbook_versions WHERE tenant_id = ? AND flow_id = ?"
        " ORDER BY created_at DESC, version DESC LIMIT 1",
        (tenant_id, flow_id),
    )
    return _version_item(latest) if latest else None


def list_flows(db: _DB, tenant_id: str) -> list[dict]:
    """按 `flow_id` 聚合 live/latest；**只含本租户行**，不合并 `tenant_id=''` 内置行。

    内置 Playbook 由 `scenario.playbooks.loader` 从文件系统读取，API 层自行合并。
    """
    groups = _query(
        db,
        "SELECT flow_id, COUNT(*) AS version_count, MAX(created_at) AS updated_at"
        " FROM playbook_versions WHERE tenant_id = ?"
        " GROUP BY flow_id ORDER BY updated_at DESC, flow_id",
        (tenant_id,),
    )
    out: list[dict] = []
    for group in groups:
        item = dict(group)
        flow_id = str(item.get("flow_id") or "")
        latest = _one(
            db,
            "SELECT version, pack_id, pack_version, status, maturity, claim_ceiling,"
            " semantic_hash, created_at FROM playbook_versions"
            " WHERE tenant_id = ? AND flow_id = ?"
            " ORDER BY created_at DESC, version DESC LIMIT 1",
            (tenant_id, flow_id),
        ) or {}
        live = get_live(db, tenant_id, flow_id) or {}
        out.append({
            "flow_id": flow_id,
            "pack_id": latest.get("pack_id") or "",
            "pack_version": latest.get("pack_version") or "",
            "latest_version": latest.get("version") or "",
            "status": latest.get("status") or "",
            "maturity": latest.get("maturity") or "",
            "claim_ceiling": latest.get("claim_ceiling") or "",
            "semantic_hash": latest.get("semantic_hash") or "",
            "version_count": int(item.get("version_count") or 0),
            "updated_at": latest.get("created_at") or item.get("updated_at") or "",
            "published_version": live.get("published_version") or "",
            "published_hash": live.get("published_hash") or "",
            "published_at": live.get("published_at") or "",
            "previous_version": live.get("previous_version") or "",
            "shadow_version": live.get("shadow_version") or "",
            "persisted": True,
        })
    return out


# ---------------------------------------------------------------------------
# 写：版本 / 发布指针 / 审计
# ---------------------------------------------------------------------------


def _ir_object(ir_json: Any) -> dict[str, Any]:
    if isinstance(ir_json, dict):
        return dict(ir_json)
    if hasattr(ir_json, "model_dump"):
        return dict(ir_json.model_dump(mode="json"))
    if isinstance(ir_json, (str, bytes)):
        try:
            data = json.loads(ir_json)
        except (TypeError, ValueError) as exc:
            raise StoreConflict(
                "invalid_ir",
                f"ir_json 不是合法 JSON：{ir_json[:120]!r}",
                "ir_json is not valid JSON",
            ) from exc
        if isinstance(data, dict):
            return data
    raise StoreConflict("invalid_ir", "ir_json 必须是完整 PackFlow 对象",
                        "ir_json must be a full PackFlow object")


def save_version(db: _DB, *, tenant_id: str, flow_id: str, pack_id: str,
                 ir_json: Any, semantic_hash: str, status: str = "draft",
                 maturity: str = "draft", changelog: Any = "",
                 created_by: str = "", based_on_version: str = "") -> dict:
    """写入一个**新的**版本行；同 `(tenant, flow, version)` 已存在即冲突。

    `version` 从 IR 中读取（`PackFlow.version`）：Store 不另外维护版本号来源，
    避免「IR 说 1.0.1、行里写 1.0.0」的双写漂移。

    `based_on_version` 是**追加的可选参数**（默认 `""`，与旧调用完全等价）：
    harness apply 产出的版本要记下它的基准版本（契约 §7.0.6）。
    """
    ir = _ir_object(ir_json)
    version = str(ir.get("version") or "").strip()
    if based_on_version and not _VERSION_RE.match(str(based_on_version)):
        raise StoreConflict(
            "invalid_based_on_version",
            f"based_on_version={based_on_version!r} 不是 x.y.z",
            f"based_on_version={based_on_version!r} is not x.y.z",
        )
    if not _VERSION_RE.match(version):
        raise StoreConflict(
            "invalid_ir",
            f"IR.version={version!r} 不是 x.y.z",
            f"IR.version={version!r} is not x.y.z",
        )
    if ir.get("flow_id") and str(ir.get("flow_id")) != flow_id:
        raise StoreConflict(
            "flow_id_mismatch",
            f"IR.flow_id={ir.get('flow_id')!r} 与入参 {flow_id!r} 不一致",
            "IR.flow_id does not match the flow_id argument",
        )
    if ir.get("pack_id") and str(ir.get("pack_id")) != pack_id:
        raise StoreConflict(
            "pack_id_mismatch",
            f"IR.pack_id={ir.get('pack_id')!r} 与入参 {pack_id!r} 不一致",
            "IR.pack_id does not match the pack_id argument",
        )
    claim_ceiling = str(ir.get("claim_ceiling") or "suspected")
    if claim_ceiling not in _CLAIM_LEVELS:
        raise StoreConflict(
            "invalid_claim_ceiling",
            f"claim_ceiling={claim_ceiling!r} 非法",
            f"claim_ceiling={claim_ceiling!r} is invalid",
        )
    if not str(semantic_hash or "").strip():
        raise StoreConflict(
            "invalid_semantic_hash",
            "semantic_hash 不能为空（版本同性与回放都依赖它）",
            "semantic_hash must not be empty",
        )
    if status not in _STATUSES:
        raise StoreConflict("invalid_status", f"status={status!r} 非法",
                            f"status={status!r} is invalid")
    if maturity not in _MATURITIES:
        raise StoreConflict("invalid_maturity", f"maturity={maturity!r} 非法",
                            f"maturity={maturity!r} is invalid")

    now = _now()
    published_at = now if status == "published" else None
    params = (
        _new_id(), tenant_id, flow_id, version, pack_id, "", semantic_hash, "",
        status, maturity, claim_ceiling, _canonical(ir), "{}",
        _json_text(changelog, {}), "{}", based_on_version, created_by, now,
        published_at, None,
    )
    try:
        with db.tx() as cur:
            cur.execute(
                "SELECT 1 AS x FROM playbook_versions"
                " WHERE tenant_id = ? AND flow_id = ? AND version = ?",
                (tenant_id, flow_id, version),
            )
            if cur.fetchone():
                raise StoreConflict(
                    "version_exists",
                    f"{flow_id}@{version} 已存在；版本不可覆盖，请提升版本号",
                    f"{flow_id}@{version} already exists; versions are immutable",
                    version=version,
                )
            cur.execute(
                "INSERT INTO playbook_versions (id, tenant_id, flow_id, version, pack_id,"
                " pack_version, semantic_hash, layout_hash, status, maturity, claim_ceiling,"
                " ir_json, ui_json, changelog_json, review_json, based_on_version, created_by,"
                " created_at, published_at, archived_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                params,
            )
    except StoreConflict:
        raise
    except Exception as exc:  # noqa: BLE001
        _guard(exc)
        text = str(exc).lower()
        if "unique" in text or "duplicate key" in text:
            raise StoreConflict(
                "version_exists",
                f"{flow_id}@{version} 已存在；版本不可覆盖",
                f"{flow_id}@{version} already exists",
                version=version,
            ) from exc
        raise
    saved = get_version(db, tenant_id, flow_id, version)
    if saved is None:  # pragma: no cover - 插入成功却读不到属于存储故障
        raise StoreUnavailable("版本写入后读回失败", "Version row is unreadable after insert")
    return saved


def set_live(db: _DB, *, tenant_id: str, flow_id: str, version: str, actor: str) -> None:
    """移动发布指针（publish / rollback 共用）；**只改指针与该版本状态**。

    不做发布门禁（lint/评测/It-Match/角色都由 API 层判定）；发布/回滚的
    「同一事务里更新版本状态与指针」在这里收口，避免指针悬空。
    """
    now = _now()
    with db.tx() as cur:
        cur.execute(
            "SELECT version, status, published_at, semantic_hash FROM playbook_versions"
            " WHERE tenant_id = ? AND flow_id = ? AND version = ?",
            (tenant_id, flow_id, version),
        )
        row = cur.fetchone()
        if not row:
            raise StoreConflict(
                "version_not_found",
                f"{flow_id}@{version} 不存在，无法移动发布指针",
                f"{flow_id}@{version} does not exist",
                version=version,
            )
        current = dict(row)
        semantic_hash = str(current.get("semantic_hash") or "")
        cur.execute(
            "SELECT published_version, previous_version FROM playbook_live"
            " WHERE tenant_id = ? AND flow_id = ?",
            (tenant_id, flow_id),
        )
        live = cur.fetchone()
        live_row = dict(live) if live else {}
        old = str(live_row.get("published_version") or "")
        previous = old if old and old != version else str(
            live_row.get("previous_version") or "")
        published_at = current.get("published_at") or now

        cur.execute(
            "UPDATE playbook_versions SET status = 'published', published_at = ?"
            " WHERE tenant_id = ? AND flow_id = ? AND version = ?",
            (published_at, tenant_id, flow_id, version),
        )
        if live:
            cur.execute(
                "UPDATE playbook_live SET published_version = ?, published_hash = ?,"
                " published_at = ?, published_by = ?, previous_version = ?,"
                " shadow_version = CASE WHEN shadow_version = ? THEN '' ELSE shadow_version END,"
                " updated_at = ? WHERE tenant_id = ? AND flow_id = ?",
                (
                    version, semantic_hash, now, actor, previous, version, now,
                    tenant_id, flow_id,
                ),
            )
        else:
            cur.execute(
                "INSERT INTO playbook_live (tenant_id, flow_id, published_version,"
                " published_hash, published_at, published_by, previous_version,"
                " shadow_version, shadow_started_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,'',NULL,?)",
                (
                    tenant_id, flow_id, version, semantic_hash,
                    now, actor, previous, now,
                ),
            )


def write_audit(db: _DB, *, tenant_id: str, flow_id: str, action: str, actor: str,
                version: str = "", before: Any = None, after: Any = None,
                detail: Any = None) -> None:
    """域内审计：前后值 + 规范化哈希（同一性比对用它，JSON 留原值）。"""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO playbook_audit (audit_id, tenant_id, flow_id, version, action,"
            " actor_id, actor, before_hash, after_hash, before_json, after_json,"
            " detail_json, request_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'',?)",
            (
                _new_id(), tenant_id, flow_id, version, action, "", actor,
                _hash_json(before), _hash_json(after),
                _json_text(before, {}), _json_text(after, {}),
                _json_text(detail, {}), _now(),
            ),
        )


def update_layout(db: _DB, *, tenant_id: str, flow_id: str, version: str,
                  ui: Any, layout_hash: str = "") -> dict:
    """只更新画布布局（`ui_json` / `layout_hash`）；不产生新语义版本（spec Edge Cases）。

    这是 `save_version` 的补充：布局变化不写 `ir_json`、不改 `semantic_hash`，
    API 5.1 的「只有 ui 变化」分支用它。版本不存在 → `StoreConflict(version_not_found)`。
    """
    row = _select_version(db, tenant_id, flow_id, version)
    if not row:
        raise StoreConflict(
            "version_not_found",
            f"{flow_id}@{version} 不存在",
            f"{flow_id}@{version} does not exist",
            version=version,
        )
    computed = layout_hash or _layout_hash(ui)
    with db.tx() as cur:
        cur.execute(
            "UPDATE playbook_versions SET ui_json = ?, layout_hash = ?"
            " WHERE tenant_id = ? AND flow_id = ? AND version = ?",
            (_json_text(ui, {}), computed, tenant_id, flow_id, version),
        )
    updated = get_version(db, tenant_id, flow_id, version)
    if updated is None:  # pragma: no cover
        raise StoreUnavailable("布局写入后读回失败", "Version row is unreadable after update")
    return updated


# ---------------------------------------------------------------------------
# harness 作业（`playbook_harness_jobs`，V21 第 3 张表）
# ---------------------------------------------------------------------------
#: 表列约束里的合法值（与 V21 CHECK 一致；写库前先查，避免只剩下层约束报错）。
_JOB_STATUSES = ("queued", "running", "succeeded", "failed", "canceled", "expired", "applied")
_JOB_STAGES = ("queued", "read_ir", "generate_patch", "validate", "dry_run", "diff", "done", "failed")

#: 对外友好字段名 → 列名；JSON 列在写入前序列化。
_JOB_FIELD_COLUMNS = {
    "status": "status",
    "stage": "stage",
    "steps": "steps_json",
    "patch": "patch_json",
    "diff": "diff_json",
    "issues": "issues_json",
    "summary_zh": "summary_zh",
    "summary_en": "summary_en",
    "proposed_version": "proposed_version",
    "applied_version": "applied_version",
    "model_profile_id": "model_profile_id",
    "model_name": "model_name",
    "prompt_version": "prompt_version",
    "tokens_in": "tokens_in",
    "tokens_out": "tokens_out",
    "cost_usd": "cost_usd",
    "error_code": "error_code",
    "error_detail_zh": "error_detail_zh",
    "error_detail_en": "error_detail_en",
    "cancel_reason": "cancel_reason",
    "applied_at": "applied_at",
    "started_at": "started_at",
    "ended_at": "ended_at",
    "expires_at": "expires_at",
    "base_version": "base_version",
    "base_semantic_hash": "base_semantic_hash",
}
_JOB_JSON_FIELDS = ("steps", "patch", "diff", "issues")

#: 读出来时把 JSON 列解析回结构（其余列原样）。
_JOB_JSON_DEFAULTS: dict[str, Any] = {
    "steps": [],
    "patch": {},
    "diff": {},
    "issues": [],
}


def _job_item(row: Any) -> dict[str, Any] | None:
    data = _as_dict(row)
    if data is None:
        return None
    for field, default in _JOB_JSON_DEFAULTS.items():
        data[field] = _loads(data.get(f"{field}_json"), default)
        data.pop(f"{field}_json", None)
    return data


def _job_json_text(field: str, value: Any, default: Any) -> str:
    if field in _JOB_JSON_FIELDS:
        return _json_text(value, default)
    return "" if value is None else str(value)


def save_job(db: _DB, *, job_id: str, tenant_id: str, user_id: str, flow_id: str,
             base_version: str, base_semantic_hash: str, instruction: str, scope: str,
             status: str, stage: str, steps: Any, patch: Any, diff: Any, issues: Any,
             summary_zh: str, summary_en: str, proposed_version: str,
             model_name: str = "", prompt_version: str = "playbook-harness@1",
             error_code: str = "", error_detail_zh: str = "", error_detail_en: str = "",
             expires_at: str = "") -> dict:
    """写入一条 harness 作业行；同 `job_id` 已存在 → `StoreConflict(job_exists)`。

    只做持久化：阶段机/补丁合法性都在 `agent/playbook/harness.py`。
    """
    if not str(job_id or "").strip():
        raise StoreConflict("invalid_job_id", "job_id 不能为空", "job_id must not be empty")
    for field, value, allowed in (("status", status, _JOB_STATUSES),
                                  ("stage", stage, _JOB_STAGES)):
        if str(value) not in allowed:
            raise StoreConflict(
                "invalid_job_state",
                f"{field}={value!r} 非法；合法值 {', '.join(allowed)}",
                f"{field}={value!r} is invalid; allowed: {', '.join(allowed)}",
            )
    now = _now()
    columns = (
        "job_id", "tenant_id", "user_id", "flow_id", "base_version",
        "base_semantic_hash", "instruction", "scope", "status", "stage",
        "steps_json", "patch_json", "diff_json", "issues_json", "summary_zh",
        "summary_en", "proposed_version", "applied_version", "model_profile_id",
        "model_name", "prompt_version", "tokens_in", "tokens_out", "cost_usd",
        "error_code", "error_detail_zh", "error_detail_en", "cancel_reason",
        "applied_at", "created_at", "started_at", "ended_at", "expires_at",
    )
    values = (
        str(job_id), tenant_id, user_id, str(flow_id), str(base_version or ""),
        str(base_semantic_hash or ""), str(instruction or "")[:2000], str(scope or "flow"),
        str(status), str(stage), _job_json_text("steps", steps, []),
        _job_json_text("patch", patch, {}), _job_json_text("diff", diff, {}),
        _job_json_text("issues", issues, []), str(summary_zh or ""), str(summary_en or ""),
        str(proposed_version or ""), "", "", str(model_name or ""), str(prompt_version or ""),
        0, 0, 0.0, str(error_code or ""), str(error_detail_zh or ""),
        str(error_detail_en or ""), "", None, now, None, None, str(expires_at or now),
    )
    placeholders = ",".join("?" * len(columns))
    try:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO playbook_harness_jobs (" + ", ".join(columns) + ")"
                " VALUES (" + placeholders + ")",
                values,
            )
    except Exception as exc:  # noqa: BLE001
        _guard(exc)
        text = str(exc).lower()
        if "unique" in text or "duplicate key" in text:
            raise StoreConflict(
                "job_exists", f"作业 {job_id} 已存在", f"Job {job_id} already exists",
                job_id=job_id,
            ) from exc
        raise
    saved = _get_job(db, job_id, tenant_id, user_id)
    if saved is None:  # pragma: no cover - 插入成功却读不到属于存储故障
        raise StoreUnavailable("作业写入后读回失败", "Job row is unreadable after insert")
    return saved


def _get_job(db: _DB, job_id: str, tenant_id: str = "", user_id: str = "") -> dict | None:
    sql = "SELECT * FROM playbook_harness_jobs WHERE job_id = ?"
    params: list[Any] = [str(job_id)]
    if tenant_id:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    return _job_item(_one(db, sql, tuple(params)))


def get_job(db: _DB, tenant_id: str, user_id: str, job_id: str) -> dict | None:
    """读自己（同租户 + 同用户）的作业；别人的作业/不存在都返回 None（同形 404）。"""
    return _get_job(db, job_id, tenant_id, user_id)


def update_job(db: _DB, job_id: str, *, tenant_id: str = "", user_id: str = "",
               **fields: Any) -> dict | None:
    """按需更新作业字段；不存在（或不在给定租户/用户下）返回 None。

    `tenant_id` / `user_id` 是可选的收窄条件：API 层必须传，避免只凭 job_id
    改到别人的作业。
    """
    if not fields:
        return _get_job(db, job_id, tenant_id, user_id)
    sets: list[str] = []
    params: list[Any] = []
    for field, value in fields.items():
        column = _JOB_FIELD_COLUMNS.get(field)
        if column is None:
            raise StoreError(
                "unknown_field",
                f"作业不支持更新字段 {field!r}；允许 {', '.join(sorted(_JOB_FIELD_COLUMNS))}",
                f"Job field {field!r} is not updatable",
            )
        if field == "status" and str(value) not in _JOB_STATUSES:
            raise StoreConflict("invalid_job_state", f"status={value!r} 非法",
                                f"status={value!r} is invalid")
        if field == "stage" and str(value) not in _JOB_STAGES:
            raise StoreConflict("invalid_job_state", f"stage={value!r} 非法",
                                f"stage={value!r} is invalid")
        if field in _JOB_JSON_FIELDS:
            default = _JOB_JSON_DEFAULTS[field]
            params.append(_job_json_text(field, value, default))
        else:
            params.append(value)
        sets.append(f"{column} = ?")
    sql = "UPDATE playbook_harness_jobs SET " + ", ".join(sets) + " WHERE job_id = ?"
    params.append(str(job_id))
    if tenant_id:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    with db.tx() as cur:
        cur.execute(
            "SELECT job_id FROM playbook_harness_jobs WHERE job_id = ?"
            + (" AND tenant_id = ?" if tenant_id else "")
            + (" AND user_id = ?" if user_id else ""),
            (str(job_id), *([tenant_id] if tenant_id else []), *([user_id] if user_id else [])),
        )
        if not cur.fetchone():
            return None
        cur.execute(sql, tuple(params))
    return _get_job(db, job_id, tenant_id, user_id)


__all__ = [
    "SCHEMA_TABLES",
    "StoreConflict",
    "StoreError",
    "StoreUnavailable",
    "available",
    "get_job",
    "get_live",
    "get_version",
    "list_flows",
    "list_versions",
    "save_job",
    "save_version",
    "set_live",
    "update_job",
    "update_layout",
    "write_audit",
]
