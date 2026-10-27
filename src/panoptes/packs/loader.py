"""领域包加载、校验、版本与成熟度门禁（011 FR-059/063/064）。"""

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
