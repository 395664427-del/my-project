"""能力注册表与路由（011 FR-017/018/024/081）。

设计取舍：

- **描述符是数据，不是代码分支**：路由只看 `kind/tasks/health/deployment/policy`，
  不在调用点写“如果有 VLM 就用 VLM”的隐藏规则。
- **health 来自真实状态**：模型档案、权重文件、检索开关在构造时探测；探测不到就
  `unavailable`/`unknown`，绝不把“没配置”写成“ready”。
- **路由必须留痕**：每次选择都产出候选、分数、选择、降级链与版本；调用方写
  `routing_decisions`，不得静默替换成更弱的能力。
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..platform.config import PlatformSettings
from ..platform.db import Database, now_iso
from ..platform.security import gen_id


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class CapabilityModalities(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: list[str] = Field(min_length=1)
    output: list[str] = Field(min_length=1)


class CapabilityCost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["compute", "token", "request", "license", "zero"]
    unit: str = Field(min_length=1)
    estimate: float = Field(ge=0.0)
    currency: str = "USD"


class CapabilityLatency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p50_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)


class CapabilityQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["measured", "unknown"] = "unknown"
    benchmark: str = ""
    metric: str = ""
    value: float | None = None
    sample_size: int | None = Field(default=None, ge=0)
    version: str = ""

    @model_validator(mode="after")
    def _measured_needs_evidence(self) -> "CapabilityQuality":
        if self.status == "measured":
            missing = [
                name for name, value in (
                    ("benchmark", self.benchmark), ("metric", self.metric),
                    ("value", self.value), ("sample_size", self.sample_size),
                ) if value in (None, "")
            ]
            if missing:
                raise ValueError(f"quality=measured 缺少可复现字段：{missing}")
        return self


class CapabilityConstraints(BaseModel):
    model_config = ConfigDict(extra="allow")
    max_resolution: str = ""
    min_object_px: float | None = Field(default=None, ge=0.0)
    night: Literal["supported", "degraded", "unsupported", "unknown"] = "unknown"
    occlusion: Literal["supported", "degraded", "unsupported", "unknown"] = "unknown"
    notes: LocalizedText | None = None


class CapabilityDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
    kind: Literal["llm", "vlm", "embedding", "detector", "tracker", "cv",
                  "retrieval", "ocr", "asr", "sensor", "action", "agent"]
    display_name: LocalizedText
    modalities: CapabilityModalities
    tasks: list[str] = Field(min_length=1)
    deployment: list[Literal["central", "edge"]] = Field(min_length=1)
    resources: dict[str, Any] = Field(default_factory=dict)
    cost: CapabilityCost
    latency: CapabilityLatency
    quality: CapabilityQuality = Field(default_factory=CapabilityQuality)
    constraints: CapabilityConstraints = Field(default_factory=CapabilityConstraints)
    version: str = Field(min_length=1)
    health: Literal["ready", "degraded", "unavailable", "unknown"] = "unknown"
    fallback: list[str] = Field(default_factory=list)
    license: str = ""


@dataclass
class ModelSnapshot:
    """当前账号可用的模型档案快照；只含“是否可用/是否视觉”，不含密钥。"""

    configured: bool = False
    vision: bool = False
    vision_ok: bool = False
    fast_model: str = ""
    strong_model: str = ""
    source: str = ""
    base_url: str = ""


_DIRECTORY_ERRORS: dict[str, tuple[str, str]] = {
    "capability_not_found": (
        "找不到该能力，或它在当前租户和用户范围内不可见。",
        "The capability was not found or is not visible in this tenant/user scope.",
    ),
    "capability_unavailable": (
        "该能力当前不可用；这是能力缺口，不是未检出或执行成功。",
        "The capability is unavailable. This is a capability gap, not a negative detection or success.",
    ),
    "provider_not_active": (
        "Provider 尚未获得当前用途所需的 active 准入；evaluation_only 不得冒充生产能力。",
        "The provider lacks active admission for this purpose; evaluation_only is not production capability.",
    ),
    "provider_not_certified": (
        "Provider 未通过认证用途所需的独立质量门。",
        "The provider has not passed the independent quality gates required for certified use.",
    ),
    "provider_unavailable": (
        "真实 Provider 运行时不可用；未获得结果，不能据此作内容否定。",
        "The real Provider runtime is unavailable; no result was obtained and no content negative can be inferred.",
    ),
    "provider_withdrawn": (
        "Provider 已撤回，禁止新调用。",
        "The provider has been withdrawn and new invocations are forbidden.",
    ),
}


def _directory_error(code: str, capability_id: str) -> dict[str, Any]:
    zh, en = _DIRECTORY_ERRORS.get(code, _DIRECTORY_ERRORS["capability_unavailable"])
    return {
        "code": code,
        "capability_id": capability_id,
        "message": {"zh": zh, "en": en},
        "detail": {"zh": zh, "en": en},
        "detail_zh": zh,
        "detail_en": en,
        "alternatives": [{
            "zh": "在当前租户配置并准入真实 Provider，或保留显式能力缺口。",
            "en": "Configure and admit a real Provider in this tenant, or retain the explicit capability gap.",
        }],
        "certified_eligible": False,
    }


def _model_dump(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return copy.deepcopy(dict(value))
    for name in ("model_dump", "to_dict"):
        method = getattr(value, name, None)
        if callable(method):
            try:
                result = method(mode="json") if name == "model_dump" else method()
            except TypeError:
                result = method()
            if isinstance(result, Mapping):
                return copy.deepcopy(dict(result))
    return {}


def _localized_value(value: Any, capability_id: str) -> dict[str, str]:
    raw = _model_dump(value)
    zh = str(raw.get("zh") or "").strip()
    en = str(raw.get("en") or "").strip()
    if zh and en:
        return {"zh": zh, "en": en}
    # Legacy identifiers are data, not a second hand-maintained translation table.
    return {
        "zh": zh or f"既有能力 {capability_id}",
        "en": en or f"Existing capability {capability_id}",
    }


def _legacy_schema(modalities: list[str], direction: str) -> dict[str, Any]:
    """Honest 011 adapter schema; it does not invent Provider-only typed fields."""

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            direction: {
                "type": ["object", "array", "string"],
                "description": f"011 legacy {direction}; modalities={','.join(modalities)}",
            },
        },
        "additionalProperties": True,
        "x-adapter": "011-capability-descriptor",
    }


def _confirmation(permission: str) -> dict[str, Any]:
    required = permission == "write"
    return {
        "required": required,
        "status": "pending" if required else "not_required",
        "reason_code": "write_confirmation_required" if required else None,
        "policy": (
            "tool_invocation" if required else
            "per_invocation_budget_threshold" if permission == "spend" else "none"
        ),
        "confirmed_by": None,
        "confirmed_at": None,
    }


@dataclass(frozen=True)
class _LegacyEntry:
    descriptor: Any
    source: Any
    tool_card: dict[str, Any]
    display_name: dict[str, str]
    health: str
    quality: dict[str, Any]
    cost: dict[str, Any]
    adapter: str


class CapabilityDirectory:
    """043's single read directory for legacy tools and real Capability Providers.

    Provider declarations and runtimes live only in ``ProviderRegistry``; Knowledge
    Pack declarations live only in ``KnowledgePackRegistry``.  This class keeps
    tenant-scoped capability *references*, not a second manifest store.  The old
    011 descriptor and Session ``ToolDescriptor`` forms are input adapters.

    There is deliberately no question/intent routing method.  A Knowledge Pack can
    name existing candidates, while the authoritative ReAct loop chooses each call.
    Every public projection is detached data and cannot alter an execution binding.
    """

    def __init__(
        self,
        *,
        tenant_id: str,
        user_id: str,
        purpose: str = "production",
        legacy=(),
        provider_registry: Any = None,
        knowledge_registry: Any = None,
    ) -> None:
        if not str(tenant_id).strip() or not str(user_id).strip():
            raise ValueError("tenant_id and user_id are required")
        if purpose not in {"production", "evaluation", "certified"}:
            raise ValueError("unsupported capability purpose")
        self.tenant_id = str(tenant_id)
        self.user_id = str(user_id)
        self.purpose = purpose
        if provider_registry is None:
            from panoptes.providers.base import ProviderRegistry

            provider_registry = ProviderRegistry()
        if knowledge_registry is None:
            from panoptes.knowledge.packs import KnowledgePackRegistry

            knowledge_registry = KnowledgePackRegistry()
        self.provider_registry = provider_registry
        self.knowledge_registry = knowledge_registry
        self._legacy: dict[str, _LegacyEntry] = {}
        self._provider_ids: dict[str, None] = {}
        for item in legacy:
            entry = self._adapt_legacy(item)
            capability_id = str(entry.descriptor.capability_id)
            if capability_id in self._legacy:
                raise ValueError("duplicate capability_id")
            self._legacy[capability_id] = entry

    @property
    def scope(self) -> dict[str, str]:
        return {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "configuration": "tenant",
            "content": "tenant_user",
        }

    @staticmethod
    def _adapt_legacy(item: Any) -> _LegacyEntry:
        from panoptes.agent.session.invocation import ToolDescriptor

        if isinstance(item, CapabilityDescriptor):
            capability_id = item.capability_id
            input_schema = _legacy_schema(list(item.modalities.input), "input")
            output_schema = _legacy_schema(list(item.modalities.output), "output")
            permission = (
                "write" if item.kind == "action" else
                "spend" if item.cost.kind == "token" else "read"
            )
            display_name = _localized_value(item.display_name, capability_id)
            cost = item.cost.model_dump(mode="json")
            quality = item.quality.model_dump(mode="json", exclude_none=True)
            card = {
                "name": capability_id,
                "capability_id": capability_id,
                "provider_id": f"legacy.011.{capability_id}",
                "provider_version": item.version,
                "layer": "platform",
                "permission": permission,
                "input_schema_ref": "#/input_schema",
                "output_schema_ref": "#/output_schema",
                "input_schema": copy.deepcopy(input_schema),
                "output_schema": copy.deepcopy(output_schema),
                "cost": copy.deepcopy(cost),
                "latency": item.latency.model_dump(mode="json"),
                "constraints": item.constraints.model_dump(mode="json", exclude_none=True),
                "i18n": copy.deepcopy(display_name),
                "not_capable": _localized_value(item.constraints.notes, capability_id),
                "availability": item.health,
            }
            descriptor = ToolDescriptor(
                capability_id=capability_id,
                capability_version=item.version,
                provider_id=card["provider_id"],
                provider_version=item.version,
                input_schema=input_schema,
                output_schema=output_schema,
                permission=permission,
                handler=None,
            )
            return _LegacyEntry(
                descriptor=descriptor,
                source=item,
                tool_card=card,
                display_name=display_name,
                health=item.health,
                quality=quality,
                cost=cost,
                adapter="011_capability_descriptor",
            )
        if not isinstance(item, ToolDescriptor):
            raise TypeError("legacy entries must be CapabilityDescriptor or ToolDescriptor")
        capability_id = item.capability_id
        supplied_card = _model_dump(getattr(item, "tool_card_data", None))
        display_name = _localized_value(supplied_card.get("i18n"), capability_id)
        cost = _model_dump(supplied_card.get("cost")) or {
            "kind": "unknown",
            "unit": "invocation",
            "estimate": None,
            "currency": None,
            "unknown_policy": "null_not_zero",
        }
        card = supplied_card or {
            "name": capability_id,
            "layer": "platform",
            "permission": item.permission,
            "input_schema_ref": "#/input_schema",
            "output_schema_ref": "#/output_schema",
            "i18n": copy.deepcopy(display_name),
            "not_capable": {
                "zh": "仅执行 typed schema 声明的操作，不作超出证据的结论。",
                "en": "Executes only the typed-schema operation; no conclusion beyond the evidence.",
            },
        }
        card.update({
            "capability_id": capability_id,
            "provider_id": item.provider_id,
            "provider_version": item.provider_version,
            "permission": item.permission,
            "input_schema": copy.deepcopy(dict(item.input_schema)),
            "output_schema": copy.deepcopy(dict(item.output_schema or {"type": "object"})),
            "cost": copy.deepcopy(cost),
            "availability": "ready" if item.handler is not None else "unavailable",
        })
        return _LegacyEntry(
            descriptor=item,
            source=item,
            tool_card=card,
            display_name=display_name,
            health="ready" if item.handler is not None else "unavailable",
            quality={"status": "unknown"},
            cost=cost,
            adapter="session_tool_descriptor",
        )

    def legacy_descriptors(self) -> tuple[Any, ...]:
        """Return the original execution descriptors; read projections never rebuild them."""

        return tuple(entry.descriptor for entry in self._legacy.values())

    def _manifest(self, capability_id: str) -> Any | None:
        if capability_id not in self._provider_ids:
            return None
        for manifest in self.provider_registry.manifests():
            if manifest.capability_id == capability_id:
                return manifest
        return None

    def register_provider(self, manifest: Any, *, runtime: Any = None) -> dict[str, Any]:
        """Register one real public ProviderManifest in this tenant/user scope."""

        from panoptes.providers.manifest import ProviderManifest

        manifest = manifest if isinstance(manifest, ProviderManifest) else ProviderManifest.model_validate(manifest)
        capability_id = manifest.capability_id
        if capability_id in self._legacy:
            raise ValueError("duplicate capability_id")
        self.provider_registry.register(manifest, runtime=runtime)
        self._provider_ids.setdefault(capability_id, None)
        return self.projection(capability_id)

    @staticmethod
    def _withdrawn(manifest: Any) -> bool:
        if manifest.status == "withdrawn":
            return True
        try:
            from panoptes.providers.security import provider_withdrawn
        except ImportError:
            return False
        return bool(provider_withdrawn(manifest.provider_id, version=manifest.version))

    def _runtime(self, manifest: Any, *, execute: bool = False) -> Any:
        if self._withdrawn(manifest):
            if execute:
                return None
            return None
        if execute:
            return self.provider_registry.resolve(manifest.capability_id, purpose=self.purpose)
        # Health inspection is read-only.  Evaluation purpose is used solely to
        # inspect an evaluation_only runtime; admission is computed separately.
        if manifest.status not in {"active", "evaluation_only"}:
            return None
        try:
            return self.provider_registry.resolve(manifest.capability_id, purpose="evaluation")
        except Exception:
            return None

    def resolve_provider(self, capability_id: str) -> Any:
        """Explicit execution lookup, separate from every read-only projection."""

        manifest = self._manifest(capability_id)
        if manifest is None:
            from panoptes.providers.base import CapabilityGap, CapabilityGapError

            error = _directory_error("capability_not_found", capability_id)
            raise CapabilityGapError(CapabilityGap(
                capability=capability_id,
                code="capability_not_found",
                required_provider_kind="unknown",
                required_claim_support={},
                message=error["message"],
                alternatives=tuple(error["alternatives"]),
            ))
        error_code = None
        if self._withdrawn(manifest):
            error_code = "provider_withdrawn"
        elif manifest.status not in {"active", "evaluation_only"}:
            error_code = "provider_not_active"
        elif self.purpose != "evaluation" and manifest.status != "active":
            error_code = "provider_not_active"
        elif self.purpose == "certified" and manifest.quality_gate.status != "passed":
            error_code = "provider_not_certified"
        if error_code is not None:
            from panoptes.providers.base import CapabilityGap, CapabilityGapError

            error = _directory_error(error_code, capability_id)
            raise CapabilityGapError(CapabilityGap(
                capability=capability_id,
                code=error_code,
                required_provider_kind=manifest.capability.kind,
                required_claim_support=_model_dump(manifest.claim_support),
                message=error["message"],
                alternatives=tuple(error["alternatives"]),
            ))
        return self._runtime(manifest, execute=True)

    @staticmethod
    def _health(manifest: Any, runtime: Any) -> tuple[str, str | None]:
        if runtime is None:
            declared = manifest.invocation.health
            return str(declared.status), declared.reason_code
        try:
            value = runtime.health()
            if isinstance(value, Mapping):
                return str(value.get("status") or "unknown"), value.get("reason_code")
            return str(getattr(value, "status", None) or "unknown"), None
        except Exception:
            return "unavailable", "health_check_failed"

    def _provider_availability(self, manifest: Any, runtime: Any, health: str) -> tuple[bool, str | None]:
        if self._withdrawn(manifest):
            return False, "provider_withdrawn"
        if manifest.status not in {"active", "evaluation_only"}:
            return False, "provider_not_active"
        if self.purpose != "evaluation" and manifest.status != "active":
            return False, "provider_not_active"
        if self.purpose == "certified" and (
            manifest.status != "active" or manifest.quality_gate.status != "passed"
        ):
            return False, "provider_not_certified"
        if runtime is None or health == "unavailable":
            return False, "provider_unavailable"
        return True, None

    @staticmethod
    def _finish_projection(projected: dict[str, Any], lang: str) -> dict[str, Any]:
        if lang not in {"zh", "en"}:
            raise ValueError("lang must be zh or en")
        capability_id = projected["capability_id"]
        display_name = projected["display_name"]
        error = projected.get("error")
        unavailable_reason = copy.deepcopy(error["message"]) if error else None
        confirmation = projected["confirmation"]
        projected["ui"] = {
            "capability_id": capability_id,
            "label": copy.deepcopy(display_name),
            "text": display_name[lang],
            "lang": lang,
            "disabled": not projected["available"],
            "typed_schema": copy.deepcopy(projected["typed_schema"]),
            "input_schema": copy.deepcopy(projected["input_schema"]),
            "output_schema": copy.deepcopy(projected["output_schema"]),
            "tool_card": copy.deepcopy(projected["tool_card"]),
            "provider_id": projected["provider_id"],
            "provider_version": projected["provider_version"],
            "capability_version": projected["capability_version"],
            "version": projected["capability_version"],
            "scope": copy.deepcopy(projected["scope"]),
            "health": projected["health"],
            "cost": copy.deepcopy(projected["cost"]),
            "permission": projected["permission"],
            "confirmation": copy.deepcopy(confirmation),
            "requires_confirmation": confirmation["required"],
            "unavailable_reason": unavailable_reason,
        }
        projected["cli"] = {
            "capability_id": capability_id,
            "name": (projected["tool_card"] or {}).get("name", capability_id),
            "provider_id": projected["provider_id"],
            "provider_version": projected["provider_version"],
            "capability_version": projected["capability_version"],
            "version": projected["capability_version"],
            "scope": copy.deepcopy(projected["scope"]),
            "typed_schema": copy.deepcopy(projected["typed_schema"]),
            "input_schema": copy.deepcopy(projected["input_schema"]),
            "output_schema": copy.deepcopy(projected["output_schema"]),
            "health": projected["health"],
            "status": projected["status"],
            "available": projected["available"],
            "cost": copy.deepcopy(projected["cost"]),
            "permission": projected["permission"],
            "confirmation": copy.deepcopy(confirmation),
            "requires_confirmation": confirmation["required"],
            "error": copy.deepcopy(error),
        }
        return projected

    def _unknown_projection(self, capability_id: str, lang: str) -> dict[str, Any]:
        error = _directory_error("capability_not_found", capability_id)
        projected = {
            "capability_id": capability_id,
            "extension_kind": "unknown",
            "adapter": None,
            "provider": {"provider_id": None, "version": None, "status": "missing", "manifest": None},
            "provider_id": None,
            "provider_version": None,
            "capability_version": None,
            "version": None,
            "typed_schema": None,
            "input_schema": None,
            "output_schema": None,
            "tool_card": None,
            "display_name": {"zh": capability_id, "en": capability_id},
            "kind": "unknown",
            "cost": None,
            "quality": {"status": "unknown"},
            "permission": "read",
            "confirmation": _confirmation("read"),
            "health": "unavailable",
            "status": "unavailable",
            "availability": "capability_gap",
            "available": False,
            "executable": False,
            "scope": self.scope,
            "error": error,
        }
        return self._finish_projection(projected, lang)

    def _legacy_projection(self, entry: _LegacyEntry, lang: str) -> dict[str, Any]:
        descriptor = entry.descriptor
        capability_id = descriptor.capability_id
        available = entry.health != "unavailable"
        error = None if available else _directory_error("capability_unavailable", capability_id)
        permission = descriptor.permission
        projected = {
            "capability_id": capability_id,
            "extension_kind": "legacy",
            "adapter": entry.adapter,
            "provider": {
                "provider_id": descriptor.provider_id,
                "version": descriptor.provider_version,
                "status": "legacy",
                "manifest": None,
            },
            "provider_id": descriptor.provider_id,
            "provider_version": descriptor.provider_version,
            "capability_version": descriptor.capability_version,
            "version": descriptor.capability_version,
            "typed_schema": copy.deepcopy(dict(descriptor.input_schema)),
            "input_schema": copy.deepcopy(dict(descriptor.input_schema)),
            "output_schema": copy.deepcopy(dict(descriptor.output_schema or {"type": "object"})),
            "tool_card": copy.deepcopy(entry.tool_card),
            "display_name": copy.deepcopy(entry.display_name),
            "kind": getattr(entry.source, "kind", "tool"),
            "cost": copy.deepcopy(entry.cost),
            "quality": copy.deepcopy(entry.quality),
            "permission": permission,
            "confirmation": _confirmation(permission),
            "health": entry.health,
            "status": "active" if available else "unavailable",
            "availability": "available" if available else "capability_gap",
            "available": available,
            "executable": available and descriptor.handler is not None,
            "scope": self.scope,
            "error": error,
        }
        if entry.quality.get("status") != "measured":
            projected["unknown_reason"] = "not_evaluated"
        return self._finish_projection(projected, lang)

    def _provider_projection(self, manifest: Any, lang: str) -> dict[str, Any]:
        from panoptes.providers.security import redact_sidecar_manifest

        capability_id = manifest.capability_id
        runtime = self._runtime(manifest)
        health, health_reason = self._health(manifest, runtime)
        available, error_code = self._provider_availability(manifest, runtime, health)
        error = _directory_error(error_code, capability_id) if error_code else None
        if error is not None and health_reason:
            error["health_reason_code"] = str(health_reason)
        card = manifest.tool_card()
        public_manifest = redact_sidecar_manifest(manifest.to_dict())
        # The public manifest and every other interface expose the same enriched
        # Provider tool card, including actual schemas and certification limits.
        public_manifest["tool_card"] = copy.deepcopy(card)
        display_name = _localized_value(card.get("i18n") or manifest.capability.name, capability_id)
        permission = card["permission"]
        projected = {
            "capability_id": capability_id,
            "extension_kind": "provider",
            "adapter": None,
            "provider": {
                "provider_id": manifest.provider_id,
                "version": manifest.version,
                "status": manifest.status,
                "manifest": public_manifest,
            },
            "provider_id": manifest.provider_id,
            "provider_version": manifest.version,
            "capability_version": manifest.version,
            "version": manifest.version,
            "typed_schema": copy.deepcopy(manifest.input_schema),
            "input_schema": copy.deepcopy(manifest.input_schema),
            "output_schema": copy.deepcopy(manifest.output_schema),
            "tool_card": card,
            "display_name": display_name,
            "kind": manifest.capability.kind,
            "cost": copy.deepcopy(card["cost"]),
            "quality": {"status": "unknown"},
            "quality_gate": _model_dump(manifest.quality_gate),
            "permission": permission,
            "confirmation": _confirmation(permission),
            "health": health,
            "status": manifest.status,
            "availability": "available" if available else "capability_gap",
            "available": available,
            "executable": available and runtime is not None,
            "scope": self.scope,
            "error": error,
            "unknown_reason": "no_baseline" if manifest.quality_gate.status == "pending" else "not_evaluated",
        }
        return self._finish_projection(projected, lang)

    def projection(self, capability_id: str, *, lang: str = "zh") -> dict[str, Any]:
        """One capability→provider→schema→card→UI/CLI projection, always detached."""

        if lang not in {"zh", "en"}:
            raise ValueError("lang must be zh or en")
        if capability_id in self._legacy:
            projected = self._legacy_projection(self._legacy[capability_id], lang)
        else:
            manifest = self._manifest(capability_id)
            projected = (
                self._provider_projection(manifest, lang) if manifest is not None
                else self._unknown_projection(capability_id, lang)
            )
        return copy.deepcopy(projected)

    def projections(self, *, lang: str = "zh") -> list[dict[str, Any]]:
        return [
            self.projection(capability_id, lang=lang)
            for capability_id in [*self._legacy, *self._provider_ids]
        ]

    def provider_manifest(self, capability_id: str) -> dict[str, Any]:
        """Public redacted manifest plus the exact same Session projection."""

        projected = self.projection(capability_id)
        public = projected["provider"]["manifest"]
        if public is None:
            return {
                "capability_id": capability_id,
                "provider_id": None,
                "error": copy.deepcopy(projected["error"]),
                "session_projection": projected,
            }
        result = copy.deepcopy(public)
        result["session_projection"] = projected
        return result

    def register_knowledge_pack(
        self,
        payload: Mapping[str, Any] | Any,
        *,
        platform_version: str = "0.1.0",
    ) -> dict[str, Any]:
        """Reuse T139's declarative pack registry against this exact directory."""

        from panoptes.knowledge.packs import KnowledgePackError

        capabilities = {item["capability_id"]: item for item in self.projections()}
        if isinstance(payload, Mapping):
            missing = sorted({
                str(item.get("capability_id"))
                for item in (payload.get("capabilities") or [])
                if isinstance(item, Mapping)
                and str(item.get("capability_id") or "")
                and str(item.get("capability_id")) not in capabilities
            })
            if missing:
                raise KnowledgePackError(
                    "pack_no_implementation",
                    "Knowledge Pack 只能组合现有能力；缺少的能力必须来自真实 Capability Provider。",
                    "A Knowledge Pack can only compose existing capabilities; missing ones require a real Capability Provider.",
                    details={"missing_capabilities": missing, "required_provider": "capability_provider"},
                )
        manifest = self.knowledge_registry.register(
            payload,
            platform_version=platform_version,
            capabilities=capabilities,
        )
        return {
            "pack_id": manifest.pack_id,
            "version": manifest.version,
            "status": "registered",
            "declarative_only": True,
            "selection": "model_within_existing_catalog",
            "capabilities": [{
                "capability_id": item.capability_id,
                "projection": self.projection(item.capability_id),
            } for item in manifest.capabilities],
        }


def _health_rank(health: str) -> int:
    return {"ready": 3, "degraded": 2, "unknown": 1, "unavailable": 0}.get(health, 0)


def _localized(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _zero_cost() -> CapabilityCost:
    return CapabilityCost(kind="zero", unit="call", estimate=0.0)


def _weight_exists(settings: PlatformSettings, relative: str) -> bool:
    path = Path(settings.repo_root) / relative
    return path.is_file()


def build_registry(settings: PlatformSettings, *, model: ModelSnapshot | None = None,
                   db: Database | None = None, tenant_id: str = "") -> "CapabilityRegistry":
    """按真实运行状态构造能力清单。"""
    model = model or ModelSnapshot()
    descriptors: list[CapabilityDescriptor] = []

    llm_health = "ready" if model.configured else "unavailable"
    descriptors.append(CapabilityDescriptor(
        capability_id="llm.gateway.chat",
        kind="llm",
        display_name=_localized("大模型网关（对话/规划/合成）", "LLM gateway (chat/plan/compose)"),
        modalities=CapabilityModalities(input=["text"], output=["text", "json"]),
        tasks=["intent", "plan", "compose", "review", "general_chat"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=1800.0, p95_ms=6000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(night="unknown", occlusion="unknown"),
        version=model.fast_model or "unconfigured",
        health=llm_health,
        fallback=[],
        license="provider terms",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="vlm.gateway.frame_qa",
        kind="vlm",
        display_name=_localized("视觉问答（证据帧）", "Vision QA (evidence frames)"),
        modalities=CapabilityModalities(input=["image", "text"], output=["text", "json"]),
        tasks=["observe_frame", "read_scene_text", "describe_frame"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2500.0, p95_ms=9000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            max_resolution="model dependent", night="unknown", occlusion="unknown",
            notes=_localized("只回答帧内可见内容，不做事件定性", "Frame-visible content only; no event determination"),
        ),
        version=model.fast_model if (model.vision and model.vision_ok) else "unconfigured",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=[],
        license="provider terms",
    ))

    embedder = str(getattr(settings, "retrieval_embedder", "auto") or "auto")
    retrieval_on = bool(getattr(settings, "retrieval_enabled", True))
    model_dir = str(getattr(settings, "retrieval_model_dir", "") or "")
    visual_ready = retrieval_on and (
        embedder not in ("auto", "stub") and bool(model_dir) and Path(model_dir).is_dir())
    descriptors.append(CapabilityDescriptor(
        capability_id="retrieval.lexical.text",
        kind="retrieval",
        display_name=_localized("词法检索（事件/报告/标签）", "Lexical retrieval (events/reports/labels)"),
        modalities=CapabilityModalities(input=["text"], output=["text", "score"]),
        tasks=["search_text", "search_label", "task_search"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 1},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=40.0, p95_ms=250.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("召回依赖已入库文本，不是语义理解", "Recall depends on indexed text, not semantic understanding")),
        version="lexical_v1",
        health="ready" if retrieval_on else "unavailable",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="retrieval.visual.crossmodal",
        kind="embedding",
        display_name=_localized("跨模态向量检索", "Cross-modal vector retrieval"),
        modalities=CapabilityModalities(input=["text", "image", "video"], output=["vector", "score"]),
        tasks=["search_image", "search_video", "search_text_visual"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4, "memory_mb": 4096},
        cost=CapabilityCost(kind="compute", unit="query", estimate=0.0),
        latency=CapabilityLatency(p50_ms=300.0, p95_ms=1500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "视觉分是余弦相似度，不是概率；相似不等于同一目标",
                "Visual scores are cosine similarity, not probabilities; similar is not the same target",
            )),
        version=f"{embedder}:{getattr(settings, 'retrieval_mrl_dim', 768)}",
        health="ready" if visual_ready else ("degraded" if retrieval_on else "unavailable"),
        fallback=["retrieval.lexical.text"],
        license="model dependent",
    ))

    yolox = _weight_exists(settings, "var/models/yolox_s.onnx")
    dfine = _weight_exists(settings, "var/models/manifest.yaml")
    descriptors.append(CapabilityDescriptor(
        capability_id="detector.yolox.small",
        kind="detector",
        display_name=_localized("YOLOX-S 小模型（候选生成）", "YOLOX-S small detector (candidates)"),
        modalities=CapabilityModalities(input=["image", "video"], output=["boxes", "labels"]),
        tasks=["vehicle_detection", "person_detection", "candidate_generation"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 2},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=80.0, p95_ms=250.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            max_resolution="640-1280", min_object_px=12.0, night="degraded", occlusion="degraded",
            notes=_localized("只产候选，不做事件定性", "Candidates only; no event determination"),
        ),
        version="yolox-s",
        health="ready" if yolox else "unavailable",
        fallback=[],
        license="Apache-2.0 (model weights fetched separately)",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="detector.dfine.roaduser",
        kind="detector",
        display_name=_localized("D-FINE 道路用户检测", "D-FINE road-user detector"),
        modalities=CapabilityModalities(input=["image", "video"], output=["boxes", "labels", "tracks"]),
        tasks=["road_user_detection", "candidate_generation"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=120.0, p95_ms=350.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            night="degraded", occlusion="degraded",
            notes=_localized("权重与 11 类清单未在当前仓库验证", "Weights and 11-class manifest are not verified in this repo"),
        ),
        version="dfine-roaduser",
        health="ready" if dfine else "unavailable",
        fallback=["detector.yolox.small"],
        license="model dependent",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="tracker.bytetrack.generic",
        kind="tracker",
        display_name=_localized("ByteTrack 风格跟踪", "ByteTrack-style tracking"),
        modalities=CapabilityModalities(input=["boxes", "frames"], output=["tracks"]),
        tasks=["multi_object_tracking", "timeline"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 1},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=15.0, p95_ms=60.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(occlusion="degraded"),
        version="bytetrack_v1",
        health="ready",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="ocr.vlm.visibility",
        kind="ocr",
        display_name=_localized("视觉模型 OCR（画面文字）", "Vision-model OCR (on-screen text)"),
        modalities=CapabilityModalities(input=["image", "text"], output=["text"]),
        tasks=["read_on_screen_text"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2000.0, p95_ms=7000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("仅限可见文字；不保证逐字准确", "Visible text only; verbatim accuracy not guaranteed"),
        ),
        version=model.fast_model if (model.vision and model.vision_ok) else "unconfigured",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=[],
        license="provider terms",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="asr.whisper.local",
        kind="asr",
        display_name=_localized("语音转写（未接入）", "Speech transcription (not integrated)"),
        modalities=CapabilityModalities(input=["audio"], output=["text"]),
        tasks=["transcribe_audio"],
        deployment=["central"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=0.0, p95_ms=0.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("当前版本未接入音频塔", "Audio modality is not integrated in this version"),
        ),
        version="none",
        health="unavailable",
        fallback=[],
        license="n/a",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="action.platform.write",
        kind="action",
        display_name=_localized("平台写操作（需确认）", "Platform write actions (confirmation required)"),
        modalities=CapabilityModalities(input=["json"], output=["json"]),
        tasks=["start_analysis", "export_evidence", "disposition"],
        deployment=["central", "edge"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=20.0, p95_ms=100.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("Agent 只能提议；用户确认后由平台执行", "Agent may propose only; the platform executes after user confirmation"),
        ),
        version="platform-v1",
        health="ready",
        fallback=[],
        license="internal",
    ))
    # 016：执行面能力（片段粗扫 / 高价值窗口细看）。它们是"编排能力"，
    # 不新增模型；帧级 fan-out 默认关闭，只能在有子问题/ROI/触发器时启用。
    descriptors.append(CapabilityDescriptor(
        capability_id="superpod.scan.segment",
        kind="cv",
        display_name=_localized("并行片段粗扫", "Parallel segment scan"),
        modalities=CapabilityModalities(input=["video"], output=["coverage", "candidates"]),
        tasks=["coarse_scan", "candidate_timeline"],
        deployment=["central"],
        resources={"gpu": False, "cpu_cores": 8},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=600.0, p95_ms=2500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "并发受网关吞吐与租户配额约束；覆盖按真实读取帧计算，未覆盖区间不等于“没有事件”",
                "Concurrency is bounded by gateway throughput and tenant quota; coverage uses "
                "actually read frames, and unscanned intervals do not mean “nothing happened”",
            ),
        ),
        version="superpod.scan@1.0.0",
        health="ready",
        fallback=["detector.yolox.small"],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="superpod.focus.window",
        kind="cv",
        display_name=_localized("高价值窗口细看 + 帧级验证", "Window focus and frame verification"),
        modalities=CapabilityModalities(input=["video", "frames", "text"], output=["claims", "quotes"]),
        tasks=["window_review", "frame_verification", "evidence_merge"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2500.0, p95_ms=9000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "帧级 fan-out 默认关闭；必须有子问题、ROI 与 gap 触发器，且记录预算与消融",
                "Frame-level fan-out is off by default; a sub-question, ROI and gap trigger are "
                "required, and budget plus ablation must be recorded",
            ),
        ),
        version="superpod.focus@1.0.0",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=["superpod.scan.segment"],
        license="internal",
    ))
    # 032 勘查循环：能力对用户的价值不是"多一个工具"，而是"能自主决定看哪里，
    # 并且说清没看哪里"。所以 constraints 里写死亡线：它是观察级结论，不替代事件定性。
    investigation_on = bool(getattr(settings, "investigation_enabled", False))
    vision_on = bool(model.configured and model.vision and model.vision_ok)
    descriptors.append(CapabilityDescriptor(
        capability_id="agent.investigation.loop",
        kind="agent",
        display_name=_localized(
            "勘查循环（模型决定看哪里 / 未看必须披露）",
            "Investigation loop (model-chosen attention; unwatched ranges disclosed)",
        ),
        modalities=CapabilityModalities(
            input=["video", "frames", "text"], output=["claims", "evidence", "coverage"]),
        tasks=["investigate", "open_exploration", "followup_reuse", "self_correction"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4, "memory_mb": 4096},
        cost=CapabilityCost(kind="token", unit="investigation", estimate=0.0),
        latency=CapabilityLatency(p50_ms=120000.0, p95_ms=300000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "观察级结论：不替代事件定性，也不等于召回率；未看与取证失败的区间必须随答案披露",
                "Observation-level: not an event determination and not a recall claim; "
                "unwatched and failed ranges must ship with the answer",
            )),
        version="investigation.loop@1",
        health=("ready" if investigation_on and vision_on
                else "degraded" if investigation_on else "unavailable"),
        fallback=["vision.vqa.assistant"] if vision_on else [],
        license="internal",
    ))
    # 059：视频深度侦查原语、数字暗房与分层记忆目录声明（未跑真机 GT 标定一律 unknown/not_evaluated）。
    darkroom_mode = str(getattr(settings, "darkroom_mode", "physical") or "physical").strip().lower()
    neural_active = darkroom_mode == "neural"
    descriptors.append(CapabilityDescriptor(
        capability_id="inspect.darkroom.physical",
        kind="cv",
        display_name=_localized("数字暗房（物理 L_phys 视觉辅助）", "Digital darkroom (physical L_phys visual aid)"),
        modalities=CapabilityModalities(input=["frames"], output=["frames", "metadata"]),
        tasks=["roi_visual_aid", "contrast_enhancement"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 2},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=90.0, p95_ms=3500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "仅输出 RAW|ENHANCED 并排辅助读图；严禁替代原生帧或输入物理测距/分割/ReID",
                "Outputs paired RAW|ENHANCED reading aid only; never replaces raw frames or feeds geometry/mask/ReID",
            ),
        ),
        version="l_phys.v1",
        health="ready" if darkroom_mode != "off" else "unavailable",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="inspect.darkroom.neural",
        kind="detector",
        display_name=_localized("数字暗房（神经网络 L_neural 门控）", "Digital darkroom (neural L_neural GT-gated)"),
        modalities=CapabilityModalities(input=["frames"], output=["frames", "metadata"]),
        tasks=["roi_visual_aid"],
        deployment=["central"],
        resources={"gpu": True},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=300.0, p95_ms=2500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "严禁人脸恢复/生物特征识别；需通过 GT 门控与本地权重校验，否则回落 L_phys",
                "Face restoration and biometric models prohibited; fails closed to L_phys until GT gate passes",
            ),
        ),
        version="l_neural.gated@1",
        health="ready" if neural_active else "unavailable",
        fallback=["inspect.darkroom.physical"],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="memory.bookmark.anchor",
        kind="agent",
        display_name=_localized("可疑瞬时书签与 DB 长期回溯", "Visual bookmark & cross-turn DB recall"),
        modalities=CapabilityModalities(input=["frames", "text"], output=["bookmarks", "observations"]),
        tasks=["bookmark_revisit", "memory_recall"],
        deployment=["central", "edge"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=10.0, p95_ms=80.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "严格按 tenant_id+user_id 隔离；书签核销需 M-3 inspect_video_window",
                "Strictly tenant_id+user_id isolated; bookmark resolution follows M-3 inspect_video_window",
            ),
        ),
        version="bookmark.v1",
        health="ready",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="retrieval.ann.vector",
        kind="embedding",
        display_name=_localized("双后端 ANN 向量检索（pgvector / FAISS）", "Dual-backend ANN vector search (pgvector / FAISS)"),
        modalities=CapabilityModalities(input=["text", "image"], output=["hits"]),
        tasks=["cross_modal_search"],
        deployment=["central", "edge"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=25.0, p95_ms=400.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "强制先过滤 tenant_id+user_id，绝不无提示截断超过 20,000 向量；无 ANN 时回退分批精确评分",
                "Enforces tenant_id+user_id filtering and full paginated coverage beyond 20,000 vectors",
            ),
        ),
        version=str(getattr(settings, "ann_backend", "auto") or "auto"),
        health="ready",
        fallback=[],
        license="internal",
    ))
    return CapabilityRegistry(descriptors, model=model, tenant_id=tenant_id)


@dataclass
class CapabilityRegistry:
    """011 legacy router; use :meth:`as_directory` for the 043 read directory."""

    descriptors: list[CapabilityDescriptor]
    model: ModelSnapshot = field(default_factory=ModelSnapshot)
    tenant_id: str = ""

    @staticmethod
    def _placement(deployment: str) -> str:
        """部署形态 → 能力放置（central/edge）；两者不是同义词。"""
        return {
            "cloud": "central",
            "on_prem": "central",
            "hybrid": "central",
            "edge": "edge",
            "air_gapped": "edge",
            "central": "central",
        }.get(str(deployment or "").lower(), str(deployment or ""))

    def list(self, *, kind: str = "", deployment: str = "") -> list[dict]:
        placement = self._placement(deployment)
        out = []
        for d in self.descriptors:
            if kind and d.kind != kind:
                continue
            if placement and placement not in d.deployment:
                continue
            out.append(d.model_dump(mode="json", exclude_none=True))
        return out

    def get(self, capability_id: str) -> CapabilityDescriptor | None:
        for d in self.descriptors:
            if d.capability_id == capability_id:
                return d
        return None

    def as_directory(
        self,
        *,
        tenant_id: str = "",
        user_id: str,
        purpose: str = "production",
        provider_registry: Any = None,
        knowledge_registry: Any = None,
        legacy=(),
    ) -> CapabilityDirectory:
        """Adapt the old descriptors without creating another manifest authority."""

        return CapabilityDirectory(
            tenant_id=tenant_id or self.tenant_id,
            user_id=user_id,
            purpose=purpose,
            legacy=[*self.descriptors, *legacy],
            provider_registry=provider_registry,
            knowledge_registry=knowledge_registry,
        )

    def route(self, *, task: str, kind: str = "", modality: str = "",
              deployment: str = "central", policy: str = "balanced") -> dict:
        """按能力/成本/延迟/可用性选择；返回可落库的路由记录。"""
        placement = self._placement(deployment)
        candidates: list[dict] = []
        for d in self.descriptors:
            if kind and d.kind != kind:
                continue
            if task and task not in d.tasks:
                continue
            if modality and modality not in d.modalities.input:
                continue
            if placement and placement not in d.deployment:
                continue
            score = float(_health_rank(d.health) * 100)
            if d.quality.status == "measured" and d.quality.value is not None:
                score += float(d.quality.value) * 20.0
            if policy == "cost":
                score -= float(d.cost.estimate) * 100.0
            elif policy == "quality":
                score += 10.0 if d.quality.status == "measured" else 0.0
            score -= float(d.latency.p95_ms) / 1000.0
            reason = f"health={d.health}"
            if d.quality.status == "unknown":
                reason += "; quality=unknown"
            candidates.append({
                "capability_id": d.capability_id,
                "score": round(score, 3),
                "health": d.health,
                "reason": reason,
            })
        candidates.sort(key=lambda c: (-c["score"], c["capability_id"]))
        # 不可用能力可以出现在候选里（便于解释），但**不得被选中**。
        selectable = [c for c in candidates if c.get("health") != "unavailable"]
        selected = selectable[0]["capability_id"] if selectable else ""
        fallback_chain: list[str] = []
        if selected:
            descriptor = self.get(selected)
            fallback_chain = list(descriptor.fallback) if descriptor else []
        return {
            "routing_id": gen_id("rt_"),
            "request": {
                "task": task, "kind": kind, "modality": modality,
                "deployment": deployment, "policy": policy,
            },
            "candidates": candidates,
            "selected": selected,
            "fallback_chain": fallback_chain,
            "failure_reason": "" if selected else "capability_unavailable",
            "versions": {
                c["capability_id"]: (self.get(c["capability_id"]).version
                                     if self.get(c["capability_id"]) else "")
                for c in candidates
            },
            "created_at": now_iso(),
        }

    def capabilities_payload(self, *, deployment: str = "central") -> dict:
        """给 Agent/API 的“真实能力清单”；附未评测与部署限制说明。"""
        items = self.list(deployment=deployment)
        return {
            "capabilities": items,
            "deployment": deployment,
            "notes": {
                "zh": "quality=unknown 表示未在该部署上完成可复现评测；不得据此宣称准确率。",
                "en": "quality=unknown means no reproducible evaluation on this deployment; do not claim accuracy.",
            },
            "unavailable": [
                {"capability_id": c["capability_id"], "reason": "health=" + str(c["health"])}
                for c in items if c.get("health") == "unavailable"
            ],
        }


def build_capability_directory(
    settings: PlatformSettings,
    *,
    model: ModelSnapshot | None = None,
    db: Database | None = None,
    tenant_id: str,
    user_id: str,
    purpose: str = "production",
    provider_registry: Any = None,
    knowledge_registry: Any = None,
    legacy=(),
) -> CapabilityDirectory:
    """Build 043's directory with the 011 registry used only as an input adapter."""

    old = build_registry(settings, model=model, db=db, tenant_id=tenant_id)
    return old.as_directory(
        user_id=user_id,
        purpose=purpose,
        provider_registry=provider_registry,
        knowledge_registry=knowledge_registry,
        legacy=legacy,
    )


def record_routing(db: Database, decision: dict, *, tenant_id: str, user_id: str,
                   run_id: str = "", step_run_id: str = "") -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO routing_decisions (routing_id, tenant_id, user_id, run_id, step_run_id,"
            " request_json, candidates_json, selected, fallback_json, failure_reason,"
            " versions_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                decision["routing_id"], tenant_id, user_id, run_id, step_run_id,
                json.dumps(decision.get("request") or {}, ensure_ascii=False),
                json.dumps(decision.get("candidates") or [], ensure_ascii=False),
                decision.get("selected", ""),
                json.dumps(decision.get("fallback_chain") or [], ensure_ascii=False),
                decision.get("failure_reason", ""),
                json.dumps(decision.get("versions") or {}, ensure_ascii=False),
                decision.get("created_at") or now_iso(),
            ),
        )
    return decision


def list_routing(db: Database, tenant_id: str, user_id: str, *, run_id: str = "",
                 limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    params.append(max(1, min(int(limit or 100), 500)))
    rows = db.query(
        f"SELECT * FROM routing_decisions WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC LIMIT ?",
        tuple(params),
    )
    out = []
    for row in rows:
        data = dict(row)
        out.append({
            "routing_id": data["routing_id"],
            "run_id": data.get("run_id", ""),
            "request": json.loads(data.get("request_json") or "{}"),
            "candidates": json.loads(data.get("candidates_json") or "[]"),
            "selected": data.get("selected", ""),
            "fallback_chain": json.loads(data.get("fallback_json") or "[]"),
            "failure_reason": data.get("failure_reason", ""),
            "versions": json.loads(data.get("versions_json") or "{}"),
            "created_at": data.get("created_at", ""),
        })
    return out

# boundary: bc_measured_needs_baseline | evidence | 声明为实测的能力必须同时带基准集、指标、数值、样本量与版本；否则一律标为未实测 | Capabilities declared as measured must carry benchmark, metric, value, sample size and version; otherwise they are marked unknown | validator:src/panoptes/capabilities/registry.py
# boundary: bc_occlusion_gap_zero | occlusion | 目标重叠或遮挡导致的零间隙不能判为接触；模型口供与测量冲突时必须并列展示 | Zero gap caused by overlap or occlusion is not contact; when model reading conflicts with measurement both must be shown side by side | constitution:I
