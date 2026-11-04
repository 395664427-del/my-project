"""领域包加载、校验、版本与成熟度门禁（011 FR-059/063/064）。

029 段只保留装载入口（install/load/list/deprecate/purge）；
030 段补 `playbook_ref` / `agent_policy_ref` 的确定性解析（FR-043/FR-044）：
`builtin:<pack_id>` 或包内相对路径，拒绝绝对路径、`..` 与符号链接逃逸。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from ..platform.db import Database, now_iso
from .schema import PackManifest, manifest_contract

BUILTIN = {
    "traffic": "panoptes.packs.builtin.traffic",
    "water_level": "panoptes.packs.builtin.water_level",
}


class PackError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def available() -> list[str]:
    return sorted(BUILTIN)


def _load_module(pack_id: str):
    import importlib

    module = BUILTIN.get(pack_id)
    if not module:
        raise PackError("pack_not_found", pack_id)
    return importlib.import_module(module)


def load(pack_id: str) -> PackManifest:
    try:
        module = _load_module(pack_id)
    except ModuleNotFoundError as exc:  # pragma: no cover - 内置包缺失属于安装错误
        raise PackError("pack_not_found", f"{pack_id}: {exc}") from exc
    return module.manifest()


def validate_payload(payload: dict) -> PackManifest:
    try:
        return PackManifest.model_validate(payload)
    except ValidationError as exc:
        raise PackError("pack_invalid", str(exc)[:800]) from exc


def load_file(path: str | Path) -> PackManifest:
    """加载外部 pack 文件（JSON/YAML）。只做结构校验，不执行任意代码。"""
    target = Path(path)
    if not target.is_file():
        raise PackError("pack_not_found", str(target))
    raw = target.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw) if target.suffix.lower() == ".json" else yaml.safe_load(raw)
    except (ValueError, yaml.YAMLError) as exc:
        raise PackError("pack_invalid", f"{target}: {exc}") from exc
    if not isinstance(payload, dict):
        raise PackError("pack_invalid", f"{target}: 顶层必须是对象")
    return validate_payload(payload)


def publish(db: Database, manifest: PackManifest, *, tenant_id: str = "",
            status: str = "published", created_by: str = "") -> dict:
    """登记一个包版本；不覆盖历史版本（同 pack+version 幂等）。"""
    if manifest.maturity == "auto" and manifest.evaluation.baseline in ("", "none"):
        raise PackError("pack_eval_required", "auto 成熟度必须有可复现评测基线")
    existing = db.one(
        "SELECT * FROM pack_versions WHERE pack_id = ? AND version = ? AND tenant_id = ?",
        (manifest.pack_id, manifest.version, tenant_id),
    )
    if existing:
        return dict(existing)
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO pack_versions (pack_id, version, tenant_id, status, maturity,"
            " manifest_json, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (manifest.pack_id, manifest.version, tenant_id, status, manifest.maturity,
             json.dumps(manifest_contract(manifest), ensure_ascii=False), created_by, now),
        )
    row = db.one(
        "SELECT * FROM pack_versions WHERE pack_id = ? AND version = ? AND tenant_id = ?",
        (manifest.pack_id, manifest.version, tenant_id),
    )
    return dict(row) if row else {}


def list_versions(db: Database, *, tenant_id: str = "", pack_id: str = "") -> list[dict]:
    clauses = ["tenant_id = ?"]
    params: list[Any] = [tenant_id]
    if pack_id:
        clauses.append("pack_id = ?")
        params.append(pack_id)
    rows = db.query(
        f"SELECT pack_id, version, tenant_id, status, maturity, channel, rollout_percent,"
        f" created_at, created_by"
        f" FROM pack_versions WHERE {' AND '.join(clauses)}"
        " ORDER BY pack_id, created_at DESC",
        tuple(params),
    )
    return [dict(row) for row in rows]


def resolve(db: Database, pack_id: str, *, tenant_id: str = "") -> PackManifest:
    """租户固定版本优先；没有登记则回退内置包（并如实返回内置版本）。"""
    rows = db.query(
        "SELECT manifest_json, version, channel, rollout_percent FROM pack_versions"
        " WHERE pack_id = ? AND tenant_id = ? AND status = 'published'"
        " ORDER BY created_at DESC",
        (pack_id, tenant_id),
    )
    manifest: PackManifest | None = None
    canary = next((dict(row) for row in rows
                   if str(dict(row).get("channel") or "stable") == "canary"), None)
    stable = next((dict(row) for row in rows
                   if str(dict(row).get("channel") or "stable") == "stable"), None)
    chosen = stable
    if canary is not None:
        percent = max(0, min(100, int(canary.get("rollout_percent") or 0)))
        bucket = int(hashlib.sha256(
            f"{tenant_id}:{pack_id}:{canary.get('version')}".encode("utf-8")).hexdigest()[:8], 16) % 100
        if bucket < percent:
            chosen = canary
    if chosen:
        try:
            manifest = PackManifest.model_validate(json.loads(chosen["manifest_json"]))
        except (ValueError, TypeError):
            manifest = None
    if manifest is None:
        manifest = load(pack_id)
    override = db.one(
        "SELECT enabled_types FROM pack_overrides WHERE tenant_id = ? AND pack = ?",
        (tenant_id, pack_id))
    if override:
        try:
            enabled = json.loads(dict(override).get("enabled_types") or "[]")
        except (TypeError, ValueError):
            enabled = []
        if enabled:
            wanted = {str(item) for item in enabled}
            events = [event for event in manifest.ontology.events if event.id in wanted]
            if not events:
                raise PackError("pack_override_invalid", "enabled_types excludes every event")
            manifest = manifest.model_copy(update={
                "ontology": manifest.ontology.model_copy(update={"events": events}),
                "tenant_overrides": {"enabled_types": sorted(wanted)},
            })
    return manifest


def pack_catalog(db: Database | None = None, *, tenant_id: str = "") -> list[dict]:
    """能力清单/包目录：内置包 + 已登记版本；不隐藏 draft。"""
    out: list[dict] = []
    for pack_id in available():
        manifest = load(pack_id)
        versions = list_versions(db, tenant_id=tenant_id, pack_id=pack_id) if db else []
        out.append({
            "pack_id": pack_id,
            "version": manifest.version,
            "display_name": manifest.display_name.model_dump(mode="json"),
            "maturity": manifest.maturity,
            "event_count": len(manifest.ontology.events),
            "compatible_event_schema": manifest.compatible_event_schema,
            "registered_versions": versions,
        })
    return out

MATURITY_ORDER = ("draft", "shadow", "assisted", "auto")


def promote(db: Database, *, pack_id: str, tenant_id: str = "", version: str = "",
            target: str = "shadow") -> dict:
    """成熟度只允许逐级前进；`auto` 必须有可复现评测基线。"""
    if target not in MATURITY_ORDER:
        raise PackError("pack_invalid", f"unknown maturity: {target}")
    clause = "pack_id = ? AND tenant_id = ? AND status = 'published'"
    params: list[Any] = [pack_id, tenant_id]
    if version:
        clause += " AND version = ?"
        params.append(version)
    row = db.one(
        f"SELECT * FROM pack_versions WHERE {clause} ORDER BY created_at DESC LIMIT 1",
        tuple(params))
    if not row:
        raise PackError("pack_not_found", f"{pack_id}@{version or 'latest'}")
    current = dict(row)
    current_level = MATURITY_ORDER.index(current.get("maturity") or "draft")
    target_level = MATURITY_ORDER.index(target)
    if target_level > current_level + 1:
        raise PackError("maturity_skip", f"{current['maturity']} -> {target} 不允许跳级")
    manifest = json.loads(current.get("manifest_json") or "{}")
    if target == "auto":
        baseline = str(((manifest.get("evaluation") or {}).get("baseline")) or "")
        if baseline in ("", "none"):
            raise PackError("pack_eval_required", "auto 需要可复现评测基线")
        card = db.one(
            "SELECT sample_size FROM benchmark_cards WHERE pack_id = ? AND version = ?"
            " ORDER BY created_at DESC LIMIT 1",
            (pack_id, current["version"]))
        if not card or int(dict(card).get("sample_size") or 0) <= 0:
            raise PackError("pack_eval_required",
                            "auto 需要已发布且 sample_size>0 的 benchmark card")
    with db.tx() as cur:
        cur.execute(
            "UPDATE pack_versions SET maturity = ? WHERE pack_id = ? AND version = ?"
            " AND tenant_id = ?",
            (target, pack_id, current["version"], tenant_id),
        )
    return {**current, "maturity": target}


def rollback(db: Database, *, pack_id: str, tenant_id: str = "", to_version: str) -> dict:
    """回滚到指定版本：更新版本标为 rolled_back，目标版本标为 published。"""
    target = db.one(
        "SELECT * FROM pack_versions WHERE pack_id = ? AND version = ? AND tenant_id = ?",
        (pack_id, to_version, tenant_id))
    if not target:
        raise PackError("pack_not_found", f"{pack_id}@{to_version}")
    with db.tx() as cur:
        cur.execute(
            "UPDATE pack_versions SET status = 'rolled_back'"
            " WHERE pack_id = ? AND tenant_id = ? AND version <> ?",
            (pack_id, tenant_id, to_version),
        )
        cur.execute(
            "UPDATE pack_versions SET status = 'published'"
            " WHERE pack_id = ? AND version = ? AND tenant_id = ?",
            (pack_id, to_version, tenant_id),
        )
    return dict(target) | {"status": "published"}


def set_rollout(db: Database, *, pack_id: str, tenant_id: str, version: str,
                percent: int, channel: str = "canary") -> dict:
    """设置灰度比例（0–100，按租户稳定分桶）；channel=canary/stable。"""
    if channel not in ("canary", "stable"):
        raise PackError("pack_invalid", "channel must be canary/stable")
    percent = max(0, min(100, int(percent)))
    row = db.one(
        "SELECT * FROM pack_versions WHERE pack_id = ? AND version = ? AND tenant_id = ?",
        (pack_id, version, tenant_id))
    if not row:
        raise PackError("pack_not_found", f"{pack_id}@{version}")
    with db.tx() as cur:
        cur.execute(
            "UPDATE pack_versions SET channel = ?, rollout_percent = ?"
            " WHERE pack_id = ? AND version = ? AND tenant_id = ?",
            (channel, percent, pack_id, version, tenant_id))
    return {"pack_id": pack_id, "version": version, "channel": channel,
            "rollout_percent": percent}


def dry_run(manifest: PackManifest, recipe) -> dict:
    """包级 dry-run：校验 manifest、Recipe 与预算，不调用模型。"""
    from ..agent.recipes.schema import validate_dag

    order = validate_dag(recipe)
    return {
        "ok": True,
        "pack": f"{manifest.pack_id}@{manifest.version}",
        "recipe": f"{recipe.recipe_id}@{recipe.version}",
        "maturity": manifest.maturity,
        "steps": order,
        "budgets": recipe.budgets.model_dump(mode="json"),
        "requires_confirmation": True,
        "note": {
            "zh": "dry-run 只验证声明与依赖，不代表真实识别质量。",
            "en": "Dry-run validates declarations/dependencies only; it is not a detection-quality result.",
        },
    }

def publish_benchmark_card(db: Database, *, pack_id: str, version: str, dataset: str,
                           sample_size: int, metrics: dict, maturity: str = "draft",
                           known_limitations: list[str] | None = None) -> dict:
    """发布 benchmark card；没有样本量的卡不得写成 measured。"""
    if sample_size <= 0 or not metrics:
        raise PackError("pack_eval_required", "benchmark card needs sample_size>0 and metrics")
    card_id = f"bc_{pack_id}_{version}".replace(".", "_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO benchmark_cards (card_id, pack_id, version, dataset, sample_size,"
            " metrics_json, known_limitations_json, maturity, published_at, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (card_id, pack_id, version, dataset, int(sample_size),
             json.dumps(metrics, ensure_ascii=False), json.dumps(known_limitations or [],
                                                               ensure_ascii=False),
             maturity, now_iso(), now_iso()),
        )
    return get_benchmark_card(db, pack_id, version) or {}


def get_benchmark_card(db: Database, pack_id: str, version: str) -> dict | None:
    row = db.one(
        "SELECT * FROM benchmark_cards WHERE pack_id = ? AND version = ?"
        " ORDER BY created_at DESC LIMIT 1", (pack_id, version))
    if not row:
        return None
    data = dict(row)
    data["metrics"] = json.loads(data.pop("metrics_json") or "{}")
    data["known_limitations"] = json.loads(data.pop("known_limitations_json") or "[]")
    return data


def list_benchmark_cards(db: Database, *, pack_id: str = "") -> list[dict]:
    if pack_id:
        rows = db.query(
            "SELECT card_id FROM benchmark_cards WHERE pack_id = ? ORDER BY created_at DESC",
            (pack_id,))
    else:
        rows = db.query("SELECT card_id FROM benchmark_cards ORDER BY created_at DESC")
    out = []
    for row in rows:
        data = db.one("SELECT * FROM benchmark_cards WHERE card_id = ?", (dict(row)["card_id"],))
        if data:
            item = dict(data)
            item["metrics"] = json.loads(item.pop("metrics_json") or "{}")
            item["known_limitations"] = json.loads(item.pop("known_limitations_json") or "[]")
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# 029 · 统一扩展契约：唯一加载入口（install / load / list / deprecate / purge）
#
# 本段是 spec 029 的落地：外部包「安装即可用」，平台源码零改动。
# 旧的 BUILTIN/resolve/publish 路径保留但已标记 deprecated（research R9）。
# ---------------------------------------------------------------------------

import os  # noqa: E402  （保持既有头部不动，新增依赖就近声明）
import shutil  # noqa: E402

from .compatibility import check as check_compatibility  # noqa: E402
from .contract import PackManifestV2, is_safe_pack_ref  # noqa: E402
from .hash_util import collect_rule_files, content_hash  # noqa: E402
from ..platform.security import gen_id  # noqa: E402

PACKS_DIR_ENV = "PANOPTES_PACKS_DIR"
PLATFORM_VERSION = "0.1.0"
_MANIFEST_NAMES = ("manifest.yaml", "manifest.yml", "manifest.json")


def packs_root(root: str | Path | None = None) -> Path:
    return Path(root or os.environ.get(PACKS_DIR_ENV, "var/packs"))


def _manifest_path(src: Path) -> Path:
    for name in _MANIFEST_NAMES:
        candidate = src / name
        if candidate.is_file():
            return candidate
    raise PackError("manifest_missing", f"{src} 下没有 manifest.yaml / manifest.yml / manifest.json")


def _read_manifest(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw) if path.suffix.lower() == ".json" else yaml.safe_load(raw)
    except (ValueError, yaml.YAMLError) as exc:
        raise PackError("pack_invalid", f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PackError("pack_invalid", f"{path}: 顶层必须是对象")
    return data


def validate_v2(payload: dict) -> PackManifestV2:
    try:
        return PackManifestV2.model_validate(payload)
    except ValidationError as exc:
        raise PackError("pack_invalid", str(exc)[:800]) from exc


def _guard_source(src: Path) -> Path:
    """拒绝符号链接逃逸与非法目录（FR-004）。"""
    resolved = src.resolve()
    if not resolved.is_dir():
        raise PackError("pack_not_found", str(src))
    for path in resolved.rglob("*"):
        try:
            path.resolve().relative_to(resolved)
        except ValueError as exc:  # 指向包目录之外
            raise PackError("pack_path_escape", str(path)) from exc
    return resolved


def _known_capabilities() -> set[str] | None:
    """能力注册表可用时返回 id 集合；不可用返回 None（由调用方记 warning）。"""
    try:
        from ..capabilities.registry import build_registry
        from ..platform.config import PlatformSettings

        registry = build_registry(PlatformSettings())
        return {str(item.get("capability_id")) for item in registry.list()}
    except Exception:  # pragma: no cover - 注册表构造失败属环境问题
        return None


def _row(db: Database, pack_id: str, tenant_id: str) -> dict | None:
    found = db.one(
        "SELECT * FROM pack_installations WHERE tenant_id = ? AND pack_id = ?",
        (tenant_id, pack_id),
    )
    return dict(found) if found else None


def _validate_verdict_decl(decl, src: Path) -> None:
    """031 FR-011：包声明的判据必须在安装期完整可读，缺项即拒绝（不降级）。"""
    from .contract import validate_criteria_doc

    for ref in decl.criteria_ref:
        cid, _, cver = ref.partition("@")
        path = src / "criteria" / f"{cid}.json"
        if not path.is_file():
            raise PackError(
                "pack_criteria_missing",
                f"缺少判据文件 criteria/{cid}.json（引用 {ref}）")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PackError("pack_criteria_invalid", f"{ref} 读取失败：{exc}") from exc
        try:
            validate_criteria_doc(doc)
        except Exception as exc:  # noqa: BLE001 - pydantic 的 ValidationError
            raise PackError(
                "pack_criteria_incomplete",
                f"{ref} 判据不完整（正例/反例/双语缺一即拒）：{exc}") from exc
        if str(doc.get("version")) != cver:
            raise PackError(
                "pack_criteria_version_mismatch",
                f"{ref} 文件内 version={doc.get('version')} 与引用不一致")
        if doc.get("tier") not in decl.tiers:
            raise PackError(
                "pack_criteria_tier_mismatch",
                f"{ref} 的 tier={doc.get('tier')} 未在 manifest.verdict.tiers 中声明")


def install_pack(source: str | Path, *, tenant_id: str, db: Database,
                 root: str | Path | None = None, source_kind: str = "external",
                 platform_version: str = PLATFORM_VERSION) -> dict:
    """安装一份包制品。校验顺序见 FR-004/005/006/009/010/011。"""
    src = _guard_source(Path(source))
    payload = _read_manifest(_manifest_path(src))
    manifest = validate_v2(payload)

    # FR-004：外部包只声明式，不允许 Python 入口。
    if source_kind != "builtin" and manifest.entrypoint:
        raise PackError(
            "external_entrypoint",
            f"外部包不得声明 entrypoint（{manifest.entrypoint}）；只有内置包允许实现入口",
        )

    # 030 FR-043：流程/混合包必须带可解析的 Playbook；安装即失败，不留半装包。
    playbook_ref_info = resolve_playbook_ref(manifest, src)
    if manifest.agent_policy_ref:
        # 不要求文件存在（策略可后补），但逃逸/非法引用一律拒绝。
        resolve_pack_ref(manifest.agent_policy_ref, src)

    # 031 FR-011：判据完整性（缺反例/缺英文/版本或档位不一致 → 安装失败）。
    if manifest.verdict:
        _validate_verdict_decl(manifest.verdict, src)

    warnings: list[str] = []

    # FR-010：版本兼容。
    compat = check_compatibility(manifest.requires_platform, platform_version)
    if compat["status"] == "incompatible":
        raise PackError("pack_incompatible", compat["reason_zh"])
    if compat["status"] == "undeclared":
        warnings.append("requires_platform_undeclared")

    # FR-028：免费信号声明缺失的警告（不阻断，research R1）。
    if not manifest.uses_free_signals:
        warnings.append("free_signal_undeclared")

    # FR-004：所需能力必须存在。
    known = _known_capabilities()
    if known is None:
        warnings.append("capabilities_unverified")
    else:
        missing = sorted(set(manifest.requires_capabilities) - known)
        if missing:
            raise PackError("pack_capability_missing", f"平台不具备能力：{missing}")

    digest = content_hash(payload, collect_rule_files(src))

    existing = _row(db, manifest.pack_id, tenant_id)
    if existing:
        # FR-005：跨来源冲突。
        if existing["source"] != source_kind:
            raise PackError(
                "pack_source_conflict",
                f"{manifest.pack_id} 已由 {existing['source']} 安装，与本次 {source_kind} 冲突",
            )
        # FR-011：版本号未变但内容变。
        if existing["version"] == manifest.version and existing["content_hash"] != digest:
            raise PackError(
                "pack_hash_conflict",
                f"{manifest.pack_id}@{manifest.version} 内容已变化；请提升版本号",
            )

    base = packs_root(root) / tenant_id / manifest.pack_id
    dest = base / manifest.version
    base.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (existing is None or existing["version"] != manifest.version):
        shutil.rmtree(dest)
    if not dest.exists():
        shutil.copytree(src, dest)

    now = now_iso()
    if existing:
        with db.tx() as cur:
            cur.execute(
                "UPDATE pack_installations SET version = ?, content_hash = ?, maturity = ?,"
                " kind = ?, requires_platform = ?, deprecated = 0, warnings_json = ?,"
                " updated_at = ? WHERE tenant_id = ? AND pack_id = ?",
                (manifest.version, digest, manifest.maturity, manifest.kind,
                 manifest.requires_platform, json.dumps(warnings), now,
                 tenant_id, manifest.pack_id),
            )
    else:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO pack_installations (id, tenant_id, pack_id, version, content_hash,"
                " source, maturity, kind, requires_platform, deprecated, warnings_json,"
                " installed_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,0,?,?,?)",
                (gen_id("pk"), tenant_id, manifest.pack_id, manifest.version, digest,
                 source_kind, manifest.maturity, manifest.kind,
                 manifest.requires_platform, json.dumps(warnings), now, now),
            )

    return {
        "ok": True,
        "pack_id": manifest.pack_id,
        "version": manifest.version,
        "content_hash": digest,
        "source": source_kind,
        "warnings": warnings,
        "compatibility": compat,
        "playbook_ref": {
            key: playbook_ref_info[key] for key in ("ref", "kind", "pack_id", "exists")
        },
    }


def load_pack(pack_id: str, *, tenant_id: str, db: Database,
              root: str | Path | None = None) -> PackManifestV2:
    """按租户加载已安装包，并校验内容哈希未被篡改。"""
    row = _row(db, pack_id, tenant_id)
    if not row:
        raise PackError("pack_not_found", f"{pack_id}（tenant={tenant_id}）")
    src = packs_root(root) / tenant_id / pack_id / row["version"]
    payload = _read_manifest(_manifest_path(src))
    manifest = validate_v2(payload)
    # 030 FR-043：加载时重新解析；安装后被删/被改指向都要失败，不静默降级。
    resolve_playbook_ref(manifest, src)
    if manifest.agent_policy_ref:
        resolve_pack_ref(manifest.agent_policy_ref, src)
    digest = content_hash(payload, collect_rule_files(src))
    if row["content_hash"] and digest != row["content_hash"]:
        raise PackError("pack_tampered", f"{pack_id}@{row['version']} 内容与安装时不符")
    return manifest


def resolve_pack(pack_id: str, *, tenant_id: str, db: Database,
                 root: str | Path | None = None) -> dict:
    """加载并返回元信息（FR-012 要求软移除的包每次加载都给结构化警告）。"""
    manifest = load_pack(pack_id, tenant_id=tenant_id, db=db, root=root)
    row = _row(db, pack_id, tenant_id) or {}
    warnings = json.loads(row.get("warnings_json") or "[]")
    if int(row.get("deprecated") or 0):
        warnings = [*warnings, "pack_deprecated"]
    return {"manifest": manifest, "meta": row, "warnings": warnings,
            "deprecated": bool(int(row.get("deprecated") or 0))}


def list_installed(*, tenant_id: str, db: Database, include_deprecated: bool = True) -> list[dict]:
    clauses = ["tenant_id = ?"]
    params: list = [tenant_id]
    if not include_deprecated:
        clauses.append("deprecated = 0")
    rows = db.query(
        f"SELECT pack_id, version, content_hash, source, maturity, kind, requires_platform,"
        f" deprecated, warnings_json, installed_at, updated_at FROM pack_installations"
        f" WHERE {' AND '.join(clauses)} ORDER BY pack_id",
        tuple(params),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["warnings"] = json.loads(item.pop("warnings_json") or "[]")
        item["deprecated"] = bool(int(item.get("deprecated") or 0))
        out.append(item)
    return out


def deprecate_pack(pack_id: str, *, tenant_id: str, db: Database) -> dict:
    """软移除：保留可用，每次加载给警告（FR-012）。"""
    row = _row(db, pack_id, tenant_id)
    if not row:
        raise PackError("pack_not_found", pack_id)
    with db.tx() as cur:
        cur.execute(
            "UPDATE pack_installations SET deprecated = 1, updated_at = ?"
            " WHERE tenant_id = ? AND pack_id = ?",
            (now_iso(), tenant_id, pack_id),
        )
    return {"ok": True, "pack_id": pack_id, "deprecated": True}


def purge_pack(pack_id: str, *, tenant_id: str, db: Database,
               root: str | Path | None = None) -> dict:
    """硬清除：删记录与制品目录，后续引用明确失败（FR-030）。"""
    row = _row(db, pack_id, tenant_id)
    if not row:
        raise PackError("pack_not_found", pack_id)
    with db.tx() as cur:
        cur.execute("DELETE FROM pack_installations WHERE tenant_id = ? AND pack_id = ?",
                    (tenant_id, pack_id))
    target = packs_root(root) / tenant_id / pack_id
    if target.exists():
        shutil.rmtree(target)
    return {"ok": True, "pack_id": pack_id, "purged": True}


# ---------------------------------------------------------------------------
# 030 · Playbook / agent 策略引用解析（T013 / FR-043）
#
# 契约只有两种取值：`builtin:<pack_id>` 与包内相对路径。文件系统层的逃逸
# （绝对路径、`..`、符号链接指向包外）在这里收口；`contract.py` 只做字符串层。
# ---------------------------------------------------------------------------

PLAYBOOK_REF_PREFIX = "builtin:"
DEFAULT_PLAYBOOK_REF = "playbook.yaml"


def _builtin_playbook_path(pack_id: str) -> Path:
    """内置 Playbook 的磁盘位置（懒导入：本模块不在 import 时依赖 scenario 包）。"""
    from ..scenario.playbooks.loader import BUILTIN_DIR

    return BUILTIN_DIR / f"{pack_id}.yaml"


def resolve_pack_ref(ref: str, pack_dir: str | Path | None = None) -> dict:
    """解析 manifest 内的文件引用，返回确定性坐标。

    返回 `{ref, kind, pack_id, path, exists}`：
    - `kind="builtin"` 时 `path` 指向 `scenario/playbooks/builtin/<pack_id>.yaml`；
    - `kind="pack"` 时 `path` 指向**解析符号链接之后**的包内绝对路径。

    非法取值（绝对路径 / `..` / 反斜杠 / 符号链接逃逸）一律抛 `PackError`，
    不做"尽力而为"的猜测。
    """
    raw = str(ref or "").strip()
    if not raw:
        raise PackError("playbook_ref_invalid", "引用为空 / empty reference")
    if raw.startswith(PLAYBOOK_REF_PREFIX):
        if not is_safe_pack_ref(raw):
            raise PackError(
                "playbook_ref_invalid",
                f"非法内置引用：{raw!r}；应为 builtin:<pack_id> / invalid builtin ref",
            )
        pack_id = raw[len(PLAYBOOK_REF_PREFIX):]
        path = _builtin_playbook_path(pack_id)
        return {
            "ref": raw,
            "kind": "builtin",
            "pack_id": pack_id,
            "path": str(path),
            "exists": path.is_file(),
        }
    if not is_safe_pack_ref(raw):
        raise PackError(
            "playbook_ref_invalid",
            f"非法包内路径：{raw!r}（禁止绝对路径、'..' 与反斜杠） / "
            f"invalid pack-relative path: {raw!r}",
        )
    if pack_dir is None:
        raise PackError(
            "playbook_ref_invalid",
            f"{raw!r} 是包内相对路径，需要包目录才能解析 / "
            "a pack-relative ref needs the pack directory",
        )
    base = Path(pack_dir).resolve()
    if not base.is_dir():
        raise PackError("pack_not_found", str(pack_dir))
    target = (base / raw).resolve()
    if not target.is_relative_to(base):
        raise PackError(
            "pack_path_escape",
            f"{raw!r} 解析后逃逸包目录（符号链接） / "
            "ref resolves outside the pack directory (symlink)",
        )
    return {
        "ref": raw,
        "kind": "pack",
        "pack_id": "",
        "path": str(target),
        "exists": target.is_file(),
    }


def resolve_playbook_ref(manifest: PackManifestV2, pack_dir: str | Path | None = None,
                         *, required: bool | None = None) -> dict:
    """解析 `manifest.playbook_ref`；`kind=workflow|hybrid` 时文件必须存在。

    旧 manifest（无 `playbook_ref` 的 execution 包）返回空坐标，保持合法。
    """
    needed = manifest.kind in ("workflow", "hybrid") if required is None else bool(required)
    if not manifest.playbook_ref:
        if needed:
            raise PackError(
                "playbook_missing",
                f"kind={manifest.kind} 必须声明 playbook_ref / "
                f"kind={manifest.kind} requires playbook_ref",
            )
        return {"ref": "", "kind": "", "pack_id": "", "path": "", "exists": False,
                "required": False}
    info = resolve_pack_ref(manifest.playbook_ref, pack_dir)
    info["required"] = needed
    if needed and not info["exists"]:
        raise PackError(
            "playbook_missing",
            f"playbook_ref={manifest.playbook_ref!r} 指向的文件不存在 / "
            f"playbook_ref={manifest.playbook_ref!r} does not resolve to a file",
        )
    return info


def playbook_ref_payload(manifest: PackManifestV2, pack_dir: str | Path | None = None) -> dict:
    """安装/加载响应里的可序列化引用摘要（不返回绝对路径，便于跨机复现）。"""
    try:
        info = resolve_playbook_ref(manifest, pack_dir, required=False)
    except PackError as exc:
        return {"ref": manifest.playbook_ref, "ok": False, "code": exc.code,
                "detail": exc.detail}
    return {
        "ref": info["ref"],
        "kind": info["kind"],
        "pack_id": info["pack_id"],
        "exists": bool(info["exists"]),
        "ok": True,
    }

# boundary: bc_external_pack_declarative | degradation | 外部包只允许声明式内容；带可执行入口的包一律拒绝安装 | External packs are declarative only; any pack carrying an executable entrypoint is rejected at install time | validator:src/panoptes/packs/loader.py
# boundary: bc_night_suspect_only | night | 夜间仅有车灯等弱证据时，结论只能写「疑似」，不得定型为确认 | At night, when only weak evidence such as headlights exists, conclusions stay "suspected" and are never asserted | file:docs/perception-models.md


def load_execution(pack_id: str, *, tenant_id: str = "", db: Database | None = None):
    """解析执行口径的 Python 实现（唯一动态导入点，SC-005）。

    内置包走 `packs.builtin.registry.BUILTIN_MODULES`；
    外部包是**声明式**的，本版本不带 Python 实现——必须明确失败，
    不得回退到默认包（FR-004 / 诚实降级）。
    """
    import importlib

    from .builtin.registry import module_for

    target = module_for(pack_id)
    if not target:
        if db is not None and tenant_id and _row(db, pack_id, tenant_id):
            raise PackError(
                "pack_no_implementation",
                f"{pack_id} 已安装但只提供声明，未提供 Python 实现；"
                "实现仍须由部署方安装进镜像（外部包只声明式）",
            )
        raise PackError("pack_not_found", pack_id)
    module_path, attr = target.split(":")
    module = importlib.import_module(module_path)
    pack = getattr(module, attr, None)
    if pack is None:
        raise PackError("pack_no_implementation", f"{module_path} 缺少 {attr}")
    return pack


#: 旧入口的迁移说明（T026/T028）。只描述，不改行为（FR-006）。
LEGACY_REPLACEMENTS = {
    "packs.loader.load": {
        "replacement": "packs.loader.load_pack / install_pack",
        "migration_zh": "改用统一契约：先用 install_pack 安装制品，再用 load_pack 按租户加载",
        "migration_en": "Use the unified contract: install_pack then load_pack per tenant",
    },
    "capabilities.extensions.register": {
        "replacement": "packs.contract.PackManifestV2.tools / thresholds",
        "migration_zh": "算法迁入 tools[]，规则迁入 thresholds/measure_criteria，报告片段迁入 workflow 包",
        "migration_en": "Move algorithms into tools[], rules into thresholds, report snippets into workflow packs",
    },
    "scenario.loader._BUILTIN": {
        "replacement": "packs.builtin.registry.BUILTIN_MODULES + packs.loader.load_execution",
        "migration_zh": "别名表已共用；解析走 load_execution，不要直接 import_module",
        "migration_en": "Shared alias table; resolve via load_execution instead of import_module",
    },
}


def deprecated_response(entry: str) -> dict:
    """给旧入口的结构化 deprecated 响应（FR-006）。"""
    info = LEGACY_REPLACEMENTS.get(entry) or {}
    return {
        "deprecated": True,
        "entry": entry,
        "replacement": info.get("replacement", ""),
        "migration_zh": info.get("migration_zh", ""),
        "migration_en": info.get("migration_en", ""),
    }
