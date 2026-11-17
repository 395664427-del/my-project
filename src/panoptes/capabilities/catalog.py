"""客户版能力目录（029 FR-013 ~ FR-020）。

三件事：
1. **白名单投影**——`CapabilityDescriptor` 的对外视图，新增字段默认不对外（research R6）。
2. **诚实降级**——未实测一律 `unknown` + 原因码，绝不冒充 ready（FR-016）。
3. **覆盖度自检**——measured / unknown 计数与原因分布，可被运维与 CI 读取（FR-020）。

对外字段白名单见 `PUBLIC_FIELDS`；`resources`、权重路径、路由评分一律不出。
"""

from __future__ import annotations

from typing import Any

from ..platform.db import now_iso

#: 对外字段白名单（新增字段默认不对外）。
PUBLIC_FIELDS = (
    "capability_id", "display_name", "kind", "modalities", "tasks", "deployment",
    "cost", "latency", "quality", "constraints", "fallback", "license", "version",
    "health",
)

#: 未实测原因码（与 contracts/capability-catalog.schema.json 的枚举一致）。
UNKNOWN_REASONS = ("no_weights", "no_baseline", "gateway_unavailable", "not_evaluated")

_MEASURED_FIELDS = ("benchmark", "metric", "value", "sample_size", "version")


def _unknown_reason(item: dict) -> str:
    """原因码必须能解释「为什么没有数字」，不允许空泛的 not_evaluated 兜底滥用。"""
    health = str(item.get("health") or "unknown")
    version = str(item.get("version") or "")
    kind = str(item.get("kind") or "")
    if health == "unavailable" and version in ("unconfigured", ""):
        return "gateway_unavailable"
    if kind in ("detector", "tracker", "embedding", "ocr") and health in ("unavailable", "unknown"):
        return "no_weights"
    return "not_evaluated"


def _is_measured(quality: dict | None) -> bool:
    quality = dict(quality or {})
    if str(quality.get("status") or "unknown") != "measured":
        return False
    # FR-015：五要素缺一即不得以 measured 输出。
    return all(quality.get(field) not in (None, "", 0) for field in _MEASURED_FIELDS)


def _alternatives(item: dict, pool: list[dict]) -> list[str]:
    caps = [str(x) for x in (item.get("fallback") or []) if x]
    if caps:
        return caps[:3]
    mine = set(item.get("tasks") or [])
    out: list[str] = []
    for other in pool:
        if other.get("capability_id") == item.get("capability_id"):
            continue
        if mine & set(other.get("tasks") or []):
            out.append(str(other.get("capability_id")))
        if len(out) >= 3:
            break
    return out


def project(item: dict, *, deployment: str = "central", pool: list[dict] | None = None) -> dict:
    """把一条能力描述符投影成对外目录项。"""
    compact: dict[str, Any] = {key: item.get(key) for key in PUBLIC_FIELDS if key in item}
    quality = dict(item.get("quality") or {})
    if _is_measured(quality):
        compact["quality"] = {key: quality[key] for key in _MEASURED_FIELDS} | {"status": "measured"}
    else:
        compact["quality"] = {"status": "unknown"}
        compact["unknown_reason"] = _unknown_reason(item)

    deployments = [str(x) for x in (item.get("deployment") or [])]
    applicable = deployment in deployments
    compact["applicable"] = applicable
    if not applicable:
        compact["unavailable_reason"] = {
            "zh": f"该能力仅部署于 {'/'.join(deployments) or '未声明'}，当前形态为 {deployment}",
            "en": f"Capability is deployed only on {'/'.join(deployments) or 'undeclared'}; current profile is {deployment}",
        }
        compact["alternatives"] = _alternatives(item, pool or [])
    return compact


def build_ui_projection(
    registry: Any,
    capability_id: str | None = None,
    *,
    lang: str = "zh",
) -> dict | list[dict]:
    """Read-only UI view of the same 043 capability; no selection or execution."""

    if capability_id is not None:
        return registry.projection(capability_id, lang=lang)["ui"]
    return [item["ui"] for item in registry.projections(lang=lang)]


def build_cli_projection(
    registry: Any,
    capability_id: str | None = None,
    *,
    lang: str = "zh",
) -> dict | list[dict]:
    """Read-only CLI view of the same 043 capability; no selection or execution."""

    if capability_id is not None:
        return registry.projection(capability_id, lang=lang)["cli"]
    return [item["cli"] for item in registry.projections(lang=lang)]


def build_directory_catalog(registry: Any, *, lang: str = "zh") -> dict:
    """Project one CapabilityDirectory without introducing a second catalog of facts."""

    items = registry.projections(lang=lang)
    return {
        "generated_at": now_iso(),
        "scope": dict(registry.scope),
        "purpose": registry.purpose,
        "items": items,
        "ui": [item["ui"] for item in items],
        "cli": [item["cli"] for item in items],
        "coverage": _coverage(items),
        "notes": {
            "zh": "目录是只读投影；能力不可用是结构化缺口，不是未检出，也不会改变工具执行。",
            "en": "This catalog is a read-only projection; unavailable capabilities are structured gaps, not negative detections, and projections never alter execution.",
        },
    }


def build_catalog(registry: Any, *, deployment: str = "central", lang: str = "zh") -> dict:
    """Generate the 029 legacy catalog or the 043 unified read projection."""

    from .registry import CapabilityDirectory

    if isinstance(registry, CapabilityDirectory):
        return build_directory_catalog(registry, lang=lang)
    items = [dict(x) for x in registry.list()]
    projected = [project(item, deployment=deployment, pool=items) for item in items]
    return {
        "deployment": deployment,
        "generated_at": now_iso(),
        "items": projected,
        "coverage": _coverage(projected),
    }


def _coverage(items: list[dict]) -> dict:
    reasons: dict[str, int] = {}
    measured = 0
    for item in items:
        if str((item.get("quality") or {}).get("status")) == "measured":
            measured += 1
        else:
            reason = str(item.get("unknown_reason") or "not_evaluated")
            reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "total": len(items),
        "measured": measured,
        "unknown": len(items) - measured,
        "unknown_reasons": reasons,
    }


def coverage(registry: Any, *, deployment: str = "central") -> dict:
    return build_catalog(registry, deployment=deployment)["coverage"]

# boundary: bc_unknown_reason_required | degradation | 未实测的能力必须给出可读原因码，不得留空、不得写成可用 | Unmeasured capabilities must carry a readable reason code; never left blank and never shown as ready | file:src/panoptes/capabilities/catalog.py
# boundary: bc_resolution_limit | resolution | 分辨率不足导致的漏判必须写成「未看清」，不得写成「未发生」 | Misses caused by insufficient resolution must be reported as "not seen clearly", never as "did not happen" | file:src/panoptes/agent/roi_focus.py
# boundary: bc_min_object_px | min_object | 小于最小可辨像素的目标不承诺识别，报告须声明未覆盖的部分 | Targets below the minimum resolvable pixel size are not claimed; reports must state the uncovered part | file:docs/perception-models.md
