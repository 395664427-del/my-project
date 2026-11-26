"""043 Knowledge Pack / Capability Provider session extension boundary.

This module is an adapter, not a planner, provider implementation, sandbox, or second
registry of algorithm facts.  ``panoptes.knowledge.packs`` owns declarative packs,
``panoptes.providers`` owns the real Provider ABI, and 041/T017 owns execution facts,
leases and cost projection.  The single capability id is used for the typed schema,
tool card, Session ``ToolDescriptor`` and every read projection.

Knowledge Packs never add an executable capability.  A real Provider adds a descriptor
whose handler is a thin ProviderRuntime adapter.  Unknown usage is deliberately left
unknown so T017 emits its all-unknown cost entry instead of a fabricated zero.
"""
from __future__ import annotations

import copy
import math
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from .invocation import ExecutionOutcome, ToolDescriptor, ToolExecutionError

EXTENSION_ERROR_MESSAGES: dict[str, dict[str, str]] = {
    "capability_not_found": {
        "zh": "找不到该能力，或它在当前租户和用户范围内不可见。",
        "en": "The capability was not found or is not visible in this tenant/user scope.",
    },
    "duplicate_capability": {
        "zh": "同一 capability_id 不能覆盖既有能力或绑定不同实现。",
        "en": "A capability_id cannot replace an existing capability or bind a different implementation.",
    },
    "pack_no_implementation": {
        "zh": "Knowledge Pack 只有声明式知识，不能提供新算法；请注册真实 Capability Provider。",
        "en": "A Knowledge Pack is declarative only and cannot provide a new algorithm; register a real Capability Provider.",
    },
    "capability_gap": {
        "zh": "缺少完成请求所需的真实能力；请查看能力缺口和可执行替代。",
        "en": "A real capability required by the request is missing; review the gap and executable alternatives.",
    },
    "provider_withdrawn": {
        "zh": "Provider 已紧急撤回，禁止新调用，迟到结果不得合并。",
        "en": "The provider has been withdrawn; new calls are forbidden and late results must not be merged.",
    },
    "provider_unavailable": {
        "zh": "Provider 当前不可用；这表示能力缺口，不是未检出或零成本成功。",
        "en": "The provider is unavailable. This is a capability gap, not a negative detection or zero-cost success.",
    },
    "provider_load_failed": {
        "zh": "Provider 加载失败，未注册为可执行能力。",
        "en": "The provider failed to load and was not registered as executable.",
    },
    "licensed_sandbox_load_failed": {
        "zh": "许可沙箱加载 Provider 失败；未回退到进程内执行，也未声明能力可用。",
        "en": "The licensed sandbox failed to load the provider; no in-process fallback or availability was claimed.",
    },
    "invocation_context_required": {
        "zh": "Provider 调用缺少 Session 的 invocation、问题、幂等键和覆盖上下文。",
        "en": "The provider call lacks the Session invocation, question, idempotency-key and coverage context.",
    },
    "invocation_cancelled": {
        "zh": "Provider 调用已取消；结果仅可审计，不得合并进当前状态。",
        "en": "The provider invocation was cancelled; its result is audit-only and must not be merged.",
    },
    "provider_output_invalid": {
        "zh": "Provider 输出不符合其 typed schema 或成本契约。",
        "en": "The provider output does not satisfy its typed schema or cost contract.",
    },
    "unsupported_usage_dimension": {
        "zh": "Provider 返回了统一预算账本不支持的 usage 维度，未静默丢弃或改写为零。",
        "en": "The provider returned a usage dimension unsupported by the unified budget ledger; it was not dropped or zeroed.",
    },
    "provider_failed": {
        "zh": "Provider 执行失败；已保留已知成本，未将失败写成未检出。",
        "en": "Provider execution failed; known costs were preserved and the failure was not rewritten as a negative detection.",
    },
    "provider_timeout": {
        "zh": "Provider 调用超时；保留已发生成本和失败状态。",
        "en": "The provider call timed out; incurred costs and the failed state were preserved.",
    },
    "confirmation_required": {
        "zh": "该 Provider 工具调用需要单独确认后才能执行。",
        "en": "This specific provider tool invocation requires confirmation before execution.",
    },
    "scope_denied": {
        "zh": "Provider 调用跨越租户或用户边界，已拒绝。",
        "en": "The provider invocation crossed a tenant or user boundary and was denied.",
    },
    "license_denied": {
        "zh": "Provider 许可未通过审查，保持禁用。",
        "en": "The provider license review failed; it remains disabled.",
    },
    "signature_required": {
        "zh": "未签名 Provider 默认禁用。",
        "en": "Unsigned providers are disabled by default.",
    },
    "signature_invalid": {
        "zh": "Provider 签名验证失败，保持禁用。",
        "en": "Provider signature verification failed; it remains disabled.",
    },
    "pack_invalid": {
        "zh": "Knowledge Pack 声明无效，未注册。",
        "en": "The Knowledge Pack declaration is invalid and was not registered.",
    },
    "pack_incompatible": {
        "zh": "Knowledge Pack 与当前平台版本不兼容。",
        "en": "The Knowledge Pack is incompatible with the current platform version.",
    },
    "pack_prompt_rule_forbidden": {
        "zh": "Knowledge Pack 不得内联提示词或可执行规则。",
        "en": "A Knowledge Pack cannot embed prompts or executable rules.",
    },
    "pack_gt_not_independent": {
        "zh": "Knowledge Pack 的评测引用不满足独立性要求。",
        "en": "The Knowledge Pack evaluation reference does not satisfy independence requirements.",
    },
    "pack_manifest_version": {
        "zh": "Knowledge Pack manifest_version 不受支持。",
        "en": "The Knowledge Pack manifest_version is unsupported.",
    },
    "pack_withdrawn": {
        "zh": "该 Knowledge Pack 版本已撤回，不能继续注入或执行。",
        "en": "This Knowledge Pack version is withdrawn and cannot be injected or executed.",
    },
    "pack_version_conflict": {
        "zh": "同一 Knowledge Pack 版本不能写入不同内容或回退版本号。",
        "en": "A Knowledge Pack version cannot be rewritten or moved backwards.",
    },
    "pack_not_found": {
        "zh": "找不到指定 Knowledge Pack。",
        "en": "The requested Knowledge Pack was not found.",
    },
    "provider_revoked": {
        "zh": "Provider 已紧急撤回，禁止调用。",
        "en": "The provider has been revoked and cannot be invoked.",
    },
    "evaluation_only_requires_evaluation_sandbox": {
        "zh": "evaluation_only Provider 只能在显式评测沙箱中运行，不能进入生产合并。",
        "en": "An evaluation_only provider may run only in the explicit evaluation sandbox, never in a production merge.",
    },
    "offline_fake_is_evaluation_only": {
        "zh": "离线 fake 仅用于评测，不能冒充真实 Provider 或进入生产。",
        "en": "An offline fake is evaluation-only and cannot impersonate a real provider or enter production.",
    },
    "certified_requires_active_real_quality_gated_provider": {
        "zh": "certified 调用需要 active、真实且通过独立质量门的 Provider。",
        "en": "Certified invocation requires an active real provider that passed independent quality gates.",
    },
    "invalid_provider_request": {
        "zh": "ProviderRequest 不符合 ABI 契约。",
        "en": "The ProviderRequest does not satisfy the ABI contract.",
    },
    "invalid_arguments": {
        "zh": "Provider 参数不符合其 typed schema 或来源帧要求。",
        "en": "Provider arguments do not satisfy its typed schema or source-frame requirements.",
    },
    "secrets_forbidden": {
        "zh": "Provider 参数禁止携带密钥或凭证。",
        "en": "Provider arguments must not contain secrets or credentials.",
    },
    "invalid_usage": {
        "zh": "Provider usage 不符合统一成本契约；未知必须保留为 null。",
        "en": "Provider usage violates the unified cost contract; unknown values must remain null.",
    },
    "usage_unknown_mismatch": {
        "zh": "Provider usage 的 null 与 unknown_dimensions 声明不一致。",
        "en": "Provider usage nulls and unknown_dimensions declarations are inconsistent.",
    },
    "invalid_money": {
        "zh": "Provider 金额或币种无效，未按零成本处理。",
        "en": "Provider money or currency is invalid and was not treated as zero cost.",
    },
    "invalid_output": {
        "zh": "Provider 输出不符合 typed schema，已拒绝合并。",
        "en": "Provider output violated its typed schema and was rejected for merge.",
    },
    "invalid_provenance": {
        "zh": "Provider 执行 provenance 不一致，已拒绝合并。",
        "en": "Provider execution provenance is inconsistent and was rejected for merge.",
    },
    "provider_error": {
        "zh": "Provider 调用失败，未获得有效结果。",
        "en": "The provider call failed and produced no valid result.",
    },
    "user_cancelled": {
        "zh": "调用已取消；迟到结果不会合并。",
        "en": "The call was cancelled; late results will not be merged.",
    },
    "claim_support_missing": {
        "zh": "Provider 声明或证据不能支持所请求的 Claim 分面。",
        "en": "The provider declaration or evidence cannot support the requested claim facet.",
    },
}


class ExtensionError(ValueError):
    """Safe bilingual public error; raw provider output/secrets are never echoed."""

    def __init__(
        self,
        code: str,
        *,
        detail_zh: str | None = None,
        detail_en: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        fallback = EXTENSION_ERROR_MESSAGES.get(code, EXTENSION_ERROR_MESSAGES["provider_failed"])
        self.code = code
        self.message = {
            "zh": detail_zh or fallback["zh"],
            "en": detail_en or fallback["en"],
        }
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(code)

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": self.code,
            "message": copy.deepcopy(self.message),
            "detail_zh": self.message["zh"],
            "detail_en": self.message["en"],
        }
        if self.details:
            result["details"] = copy.deepcopy(self.details)
        return result


@dataclass(frozen=True)
class ExtensionInvocation:
    invocation_id: str
    question_id: str
    idempotency_key: str
    coverage_intent: Mapping[str, Any]
    investigation_id: str = ""
    working_set_revision: int = 1


_INVOCATION: ContextVar[ExtensionInvocation | None] = ContextVar(
    "panoptes_session_extension_invocation",
    default=None,
)


@contextmanager
def bind_invocation(
    *,
    invocation_id: str,
    question_id: str,
    idempotency_key: str,
    coverage_intent: Mapping[str, Any],
    investigation_id: str = "",
    working_set_revision: int = 1,
) -> Iterator[ExtensionInvocation]:
    """Bind 041 invocation facts for the ProviderRequest, without trusting tool args."""

    context = ExtensionInvocation(
        invocation_id=invocation_id,
        question_id=question_id,
        idempotency_key=idempotency_key,
        coverage_intent=copy.deepcopy(dict(coverage_intent)),
        investigation_id=investigation_id,
        working_set_revision=working_set_revision,
    )
    token = _INVOCATION.set(context)
    try:
        yield context
    finally:
        _INVOCATION.reset(token)


@dataclass(frozen=True)
class ExtensionToolDescriptor(ToolDescriptor):
    """ToolDescriptor plus immutable presentation/guard metadata for the ReAct adapter."""

    tool_card_data: Mapping[str, Any] = field(default_factory=dict, compare=False)
    extension_guard: Callable[[], None] | None = field(default=None, compare=False, repr=False)
    extension_kind: str = field(default="provider", compare=False)


@dataclass
class _ProviderEntry:
    manifest: Any
    descriptor_data: dict[str, Any]
    runtime: Any = None
    descriptor: ExtensionToolDescriptor | None = None
    tool_card: dict[str, Any] = field(default_factory=dict)
    abi_projection: dict[str, Any] = field(default_factory=dict)
    error: ExtensionError | None = None
    failed: bool = False


@dataclass(frozen=True)
class _ActiveProviderCall:
    runtime: Any
    provider_id: str
    capability_id: str


_ACTIVE_CALLS: dict[str, _ActiveProviderCall] = {}
_ACTIVE_LOCK = threading.RLock()


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return copy.deepcopy(dict(value))
    for name in ("to_dict", "model_dump", "projection"):
        method = getattr(value, name, None)
        if callable(method):
            try:
                dumped = method(mode="json") if name == "model_dump" else method()
            except TypeError:
                dumped = method()
            if isinstance(dumped, Mapping):
                return copy.deepcopy(dict(dumped))
    raise ExtensionError("provider_output_invalid")


def _manifest_dict(manifest: Any) -> dict[str, Any]:
    try:
        return _mapping(manifest)
    except ExtensionError:
        raise ExtensionError("provider_unavailable") from None


def _exception_error(exc: BaseException, *, default: str = "provider_failed") -> ExtensionError:
    if isinstance(exc, ExtensionError):
        return exc
    code = str(getattr(exc, "code", "") or default)
    gap = getattr(exc, "gap", None)
    if gap is not None and hasattr(gap, "to_dict"):
        projected = gap.to_dict()
        return ExtensionError(
            str(projected.get("code") or "capability_gap"),
            detail_zh=projected.get("detail_zh"),
            detail_en=projected.get("detail_en"),
            details=projected.get("details") if isinstance(projected.get("details"), Mapping) else None,
        )
    return ExtensionError(
        code,
        detail_zh=getattr(exc, "message_zh", None) or getattr(exc, "detail_zh", None),
        detail_en=getattr(exc, "message_en", None) or getattr(exc, "detail_en", None),
    )


def ensure_descriptor_active(descriptor: ToolDescriptor) -> None:
    guard = getattr(descriptor, "extension_guard", None)
    if guard is not None:
        guard()


def descriptor_available(descriptor: ToolDescriptor) -> bool:
    try:
        ensure_descriptor_active(descriptor)
    except ExtensionError:
        return False
    return True


def _generic_card(descriptor: ToolDescriptor) -> dict[str, Any]:
    capability_id = descriptor.capability_id
    return {
        "name": capability_id,
        "layer": "platform",
        "input_schema_ref": "#/input_schema",
        "output_schema_ref": "#/output_schema",
        "permission": descriptor.permission,
        "not_capable": {
            "zh": "仅执行其 typed schema 声明的操作，不作超出证据的结论。",
            "en": "Executes only the operation declared by its typed schema; no conclusion beyond the evidence.",
        },
        "i18n": {
            "zh": f"既有能力 {capability_id}",
            "en": f"Existing capability {capability_id}",
        },
    }


def _typed_projection(
    descriptor_data: Mapping[str, Any],
    *,
    tool_card: Mapping[str, Any],
    extension_kind: str,
    status: str,
    health: str,
    executable: bool,
    abi_projection: Mapping[str, Any] | None = None,
    error: ExtensionError | None = None,
) -> dict[str, Any]:
    input_schema = copy.deepcopy(dict(descriptor_data.get("input_schema") or {"type": "object"}))
    output_schema = copy.deepcopy(dict(descriptor_data.get("output_schema") or {"type": "object"}))
    capability_id = str(descriptor_data["capability_id"])
    provider_id = str(descriptor_data["provider_id"])
    version = str(descriptor_data["capability_version"])
    projected = {
        "capability_id": capability_id,
        "provider_id": provider_id,
        "version": version,
        "capability_version": version,
        "provider_version": str(descriptor_data["provider_version"]),
        "typed_schema": copy.deepcopy(input_schema),
        "input_schema": input_schema,
        "output_schema": output_schema,
        "tool_card": copy.deepcopy(dict(tool_card)),
        "ui": {
            "capability_id": capability_id,
            "label": copy.deepcopy(dict(tool_card.get("i18n") or {"zh": capability_id, "en": capability_id})),
            "typed_schema": copy.deepcopy(input_schema),
            "tool_card": copy.deepcopy(dict(tool_card)),
        },
        "cli": {"capability_id": capability_id, "typed_schema": copy.deepcopy(input_schema)},
        "health": health,
        "status": status,
        "extension_kind": extension_kind,
        "executable": executable,
        "declarative_only": False,
    }
    if abi_projection:
        from panoptes.providers.security import redact_sidecar_manifest

        projected["abi_projection"] = redact_sidecar_manifest(dict(abi_projection))
    if error is not None:
        projected["error"] = error.as_dict()
    return projected


class ExtensionCatalog:
    """One scoped catalog facade over existing tools, Knowledge Packs and Providers."""

    def __init__(
        self,
        *,
        tenant_id: str,
        user_id: str,
        tools=(),
        purpose: str = "production",
        provider_registry: Any = None,
        knowledge_registry: Any = None,
        sandbox_loader: Callable[..., Any] | None = None,
    ) -> None:
        if not tenant_id or not user_id:
            raise ValueError("tenant_id and user_id are required")
        if purpose not in {"production", "evaluation", "certified"}:
            raise ValueError("unsupported extension purpose")
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.purpose = purpose
        if provider_registry is None:
            from panoptes.providers.base import ProviderRegistry

            provider_registry = ProviderRegistry()
        if knowledge_registry is None:
            from panoptes.knowledge.packs import KnowledgePackRegistry

            knowledge_registry = KnowledgePackRegistry()
        self.provider_registry = provider_registry
        self.knowledge_registry = knowledge_registry
        self.sandbox_loader = sandbox_loader
        self._legacy: dict[str, ToolDescriptor] = {}
        self._providers: dict[str, _ProviderEntry] = {}
        self._packs: dict[str, dict[str, Any]] = {}
        self._pack_manifests: dict[str, Any] = {}
        self._lock = threading.RLock()
        for descriptor in tools:
            if descriptor.capability_id in self._legacy:
                raise ExtensionError("duplicate_capability")
            self._legacy[descriptor.capability_id] = descriptor

    # ------------------------------------------------------------------ read projection
    bind_invocation = staticmethod(bind_invocation)

    @staticmethod
    def _base_existing_catalog() -> dict[str, dict[str, Any]]:
        try:
            from panoptes.knowledge.packs import existing_capability_catalog

            return copy.deepcopy(existing_capability_catalog())
        except (ImportError, AttributeError):
            return {}

    def _legacy_projection(self, descriptor: ToolDescriptor) -> dict[str, Any]:
        card = getattr(descriptor, "tool_card_data", None) or _generic_card(descriptor)
        return _typed_projection(
            {
                "capability_id": descriptor.capability_id,
                "capability_version": descriptor.capability_version,
                "provider_id": descriptor.provider_id,
                "provider_version": descriptor.provider_version,
                "input_schema": descriptor.input_schema,
                "output_schema": descriptor.output_schema,
            },
            tool_card=card,
            extension_kind=getattr(descriptor, "extension_kind", "legacy"),
            status="active",
            health="ready" if descriptor.handler is not None else "unavailable",
            executable=descriptor.handler is not None,
        )

    @staticmethod
    def _provider_identity(entry: _ProviderEntry) -> tuple[str, str]:
        data = entry.descriptor_data
        return str(data["provider_id"]), str(data["provider_version"])

    def _is_withdrawn(self, entry: _ProviderEntry) -> bool:
        provider_id, version = self._provider_identity(entry)
        try:
            from panoptes.providers.security import provider_withdrawn

            if provider_withdrawn(provider_id, version=version):
                return True
        except ImportError:
            pass
        return str(_manifest_dict(entry.manifest).get("status") or "") == "withdrawn"

    def _assert_provider_active(self, capability_id: str) -> None:
        entry = self._providers[capability_id]
        if self._is_withdrawn(entry):
            raise ExtensionError("provider_withdrawn")
        if entry.error is not None:
            raise entry.error
        if entry.descriptor is None or entry.runtime is None:
            raise ExtensionError("provider_unavailable")

    def _provider_projection(self, capability_id: str) -> dict[str, Any]:
        entry = self._providers[capability_id]
        data = entry.descriptor_data
        withdrawn = self._is_withdrawn(entry)
        error = ExtensionError("provider_withdrawn") if withdrawn else entry.error
        status = "withdrawn" if withdrawn else (
            "load_failed" if entry.failed else str(_manifest_dict(entry.manifest).get("status") or "active")
        )
        health = "unavailable" if withdrawn or entry.failed else self._health(entry.runtime)
        executable = error is None and entry.descriptor is not None and entry.runtime is not None
        return _typed_projection(
            data,
            tool_card=entry.tool_card,
            extension_kind="provider",
            status=status,
            health=health,
            executable=executable,
            abi_projection=entry.abi_projection,
            error=error,
        )

    @staticmethod
    def _health(runtime: Any) -> str:
        if runtime is None:
            return "unavailable"
        try:
            value = runtime.health()
            if isinstance(value, Mapping):
                return str(value.get("status") or "unknown")
            return str(getattr(value, "status", None) or "unknown")
        except Exception:
            return "unavailable"

    def projection(self, capability_id: str | None = None) -> dict[str, Any] | list[dict[str, Any]]:
        with self._lock:
            if capability_id is None:
                return [
                    self.projection(item)
                    for item in dict.fromkeys([*self._legacy, *self._providers])
                ]
            if capability_id in self._providers:
                return self._provider_projection(capability_id)
            if capability_id in self._legacy:
                return self._legacy_projection(self._legacy[capability_id])
            inherited = self._base_existing_catalog().get(capability_id)
            if inherited is not None:
                return inherited
            raise ExtensionError("capability_not_found")

    def _capability_catalog_for_pack(self) -> dict[str, dict[str, Any]]:
        result = self._base_existing_catalog()
        for item in self.projection():
            result[item["capability_id"]] = item
        return result

    def descriptors(self) -> tuple[ToolDescriptor, ...]:
        with self._lock:
            values: list[ToolDescriptor] = list(self._legacy.values())
            for capability_id, entry in self._providers.items():
                if entry.descriptor is None:
                    continue
                try:
                    self._assert_provider_active(capability_id)
                except ExtensionError:
                    continue
                values.append(entry.descriptor)
            return tuple(values)

    def require(self, capability_id: str) -> ToolDescriptor:
        with self._lock:
            if capability_id in self._providers:
                self._assert_provider_active(capability_id)
                descriptor = self._providers[capability_id].descriptor
                assert descriptor is not None
                return descriptor
            try:
                return self._legacy[capability_id]
            except KeyError:
                raise ExtensionError("capability_not_found") from None

    def provider_manifest(self, capability_id: str) -> dict[str, Any]:
        with self._lock:
            if capability_id not in self._providers:
                raise ExtensionError("capability_not_found")
            entry = self._providers[capability_id]
            from panoptes.providers.security import redact_sidecar_manifest

            projected = redact_sidecar_manifest(_manifest_dict(entry.manifest))
            projected["tool_card"] = copy.deepcopy(entry.tool_card)
            projected["session_projection"] = self._provider_projection(capability_id)
            return projected

    def knowledge_packs(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(list(self._packs.values()))

    # ------------------------------------------------------------------ Knowledge Pack
    def register_knowledge_pack(
        self,
        payload: Mapping[str, Any] | Any,
        *,
        platform_version: str = "0.1.0",
    ) -> dict[str, Any]:
        raw = dict(payload) if isinstance(payload, Mapping) else payload
        capabilities = self._capability_catalog_for_pack()
        if isinstance(raw, Mapping):
            declared = raw.get("capabilities") or []
            missing = sorted({
                str(item.get("capability_id"))
                for item in declared
                if isinstance(item, Mapping) and str(item.get("capability_id")) not in capabilities
            })
            if missing:
                raise ExtensionError(
                    "pack_no_implementation",
                    details={"missing_capabilities": missing, "required_provider": "capability_provider"},
                )
        try:
            manifest = self.knowledge_registry.register(
                raw,
                platform_version=platform_version,
                capabilities=capabilities,
            )
        except Exception as exc:
            raise _exception_error(exc, default="pack_invalid") from None
        pack_id = str(manifest.pack_id)
        version = str(manifest.version)
        pack_capabilities = getattr(manifest, "capabilities", ())
        projected_capabilities = []
        for item in pack_capabilities:
            capability_id = str(getattr(item, "capability_id", None) or item.get("capability_id"))
            if capability_id not in capabilities:
                raise ExtensionError(
                    "pack_no_implementation",
                    details={"missing_capabilities": [capability_id], "required_provider": "capability_provider"},
                )
            projected_capabilities.append({
                "capability_id": capability_id,
                "projection": self.projection(capability_id),
            })
        record = {
            "pack_id": pack_id,
            "version": version,
            "status": "registered",
            "declarative_only": True,
            "capabilities": projected_capabilities,
        }
        with self._lock:
            if pack_id in self._packs and self._packs[pack_id] != record:
                raise ExtensionError("duplicate_capability")
            self._packs[pack_id] = record
            self._pack_manifests[pack_id] = manifest
        return copy.deepcopy(record)

    def resolve_knowledge_task(self, pack_id: str, request: Any) -> dict[str, Any]:
        with self._lock:
            try:
                manifest = self._pack_manifests[pack_id]
            except KeyError:
                raise ExtensionError("capability_not_found") from None
        from panoptes.knowledge.packs import resolve_task

        return resolve_task(
            manifest,
            request,
            capabilities=self._capability_catalog_for_pack(),
        )

    # ------------------------------------------------------------------ real Provider ABI
    @staticmethod
    def _coerce_manifest(manifest: Any) -> Any:
        if isinstance(manifest, Mapping):
            from panoptes.providers.manifest import ProviderManifest

            return ProviderManifest.model_validate(manifest)
        return manifest

    def _load_failure(self, manifest: Any, data: dict[str, Any], exc: BaseException) -> dict[str, Any]:
        capability_id = str(data["capability_id"])
        if getattr(exc, "gap", None) is not None:
            error = _exception_error(exc, default="capability_gap")
        elif self.sandbox_loader is not None:
            error = ExtensionError("licensed_sandbox_load_failed")
        elif exc.__class__.__name__ in {"SecurityError", "SandboxExecutionError"}:
            error = _exception_error(exc, default="provider_load_failed")
        else:
            error = ExtensionError("provider_load_failed")
        entry = _ProviderEntry(
            manifest=manifest,
            descriptor_data=data,
            tool_card=self._tool_card(manifest),
            abi_projection=self._abi_projection(manifest),
            error=error,
            failed=True,
        )
        with self._lock:
            self._providers[capability_id] = entry
        return self._provider_projection(capability_id)

    @staticmethod
    def _tool_card(manifest: Any) -> dict[str, Any]:
        method = getattr(manifest, "tool_card", None)
        if callable(method):
            return copy.deepcopy(dict(method()))
        data = _manifest_dict(manifest)
        return copy.deepcopy(dict(data.get("tool_card") or {}))

    @staticmethod
    def _abi_projection(manifest: Any) -> dict[str, Any]:
        method = getattr(manifest, "projection", None)
        if callable(method):
            return copy.deepcopy(dict(method()))
        return {}

    def register_provider(self, manifest: Mapping[str, Any] | Any, *, runtime: Any = None) -> dict[str, Any]:
        manifest = self._coerce_manifest(manifest)
        try:
            data = copy.deepcopy(dict(manifest.tool_descriptor()))
        except Exception as exc:
            raise _exception_error(exc, default="provider_unavailable") from None
        capability_id = str(data["capability_id"])
        provider_id = str(data["provider_id"])
        provider_version = str(data["provider_version"])
        with self._lock:
            if capability_id in self._legacy:
                raise ExtensionError("duplicate_capability")
            existing = self._providers.get(capability_id)
            if existing is not None:
                old = existing.descriptor_data
                same = (
                    str(old["provider_id"]) == provider_id
                    and str(old["provider_version"]) == provider_version
                    and old.get("input_schema") == data.get("input_schema")
                    and old.get("output_schema") == data.get("output_schema")
                )
                if not same:
                    raise ExtensionError("duplicate_capability")
                return self._provider_projection(capability_id)

        implementation_kind = str(getattr(getattr(manifest, "implementation", None), "kind", ""))
        if (
            self.purpose != "evaluation"
            and runtime is not None
            and self.sandbox_loader is None
            and implementation_kind != "builtin"
        ):
            # A caller-supplied external transport is not evidence of license,
            # signature or sandbox admission. Production/certified callers must
            # use the licensed loader or an already-reviewed ProviderRegistry.
            raise ExtensionError(
                "provider_unavailable",
                details={"reason_code": "provider_security_review_required"},
            )

        entry = _ProviderEntry(
            manifest=manifest,
            descriptor_data=data,
            tool_card=self._tool_card(manifest),
            abi_projection=self._abi_projection(manifest),
        )
        try:
            if runtime is None and self.sandbox_loader is not None:
                runtime = self.sandbox_loader(
                    manifest,
                    tenant_id=self.tenant_id,
                    user_id=self.user_id,
                    purpose=self.purpose,
                )
            self.provider_registry.register(manifest, runtime=runtime)
            entry.runtime = self.provider_registry.resolve(capability_id, purpose=self.purpose)
        except Exception as exc:
            # Loader/registry failures stay inspectable and can never become an
            # in-process fallback.  No raw exception text is exposed (it may contain
            # an artifact path, URL or credential).
            return self._load_failure(manifest, data, exc)

        def guard() -> None:
            self._assert_provider_active(capability_id)

        descriptor = ExtensionToolDescriptor(
            **data,
            handler=self._make_handler(capability_id),
            tool_card_data=entry.tool_card,
            extension_guard=guard,
            extension_kind="provider",
        )
        entry.descriptor = descriptor
        with self._lock:
            self._providers[capability_id] = entry
        return self._provider_projection(capability_id)

    def _make_handler(self, capability_id: str) -> Callable[[dict[str, Any]], ExecutionOutcome]:
        def invoke(arguments: dict[str, Any]) -> ExecutionOutcome:
            try:
                self._assert_provider_active(capability_id)
                context = _INVOCATION.get()
                if context is None:
                    raise ExtensionError("invocation_context_required")
                entry = self._providers[capability_id]
                from panoptes.providers.base import ProviderRequest, RequestBudget

                request = ProviderRequest(
                    invocation_id=context.invocation_id,
                    tenant_id=self.tenant_id,
                    user_id=self.user_id,
                    question_id=context.question_id,
                    arguments=copy.deepcopy(arguments),
                    idempotency_key=context.idempotency_key,
                    purpose=self.purpose,
                    budget=RequestBudget(),
                    coverage_intent=copy.deepcopy(dict(context.coverage_intent)),
                )
                provider_id, _ = self._provider_identity(entry)
                with _ACTIVE_LOCK:
                    _ACTIVE_CALLS[context.invocation_id] = _ActiveProviderCall(
                        runtime=entry.runtime,
                        provider_id=provider_id,
                        capability_id=capability_id,
                    )
                try:
                    response = entry.runtime.invoke(request)
                    # Withdrawal during the actual call invalidates its evidence. Cost
                    # facts are retained, but no observation/coverage is returned.
                    if self._is_withdrawn(entry):
                        partial = self._outcome(
                            response,
                            capability_id,
                            context.invocation_id,
                            context=context,
                            provider_arguments=arguments,
                        )
                        raise ExtensionError(
                            "provider_withdrawn",
                            details={"cost_entries": partial.cost_entries},
                        )
                    return self._outcome(
                        response,
                        capability_id,
                        context.invocation_id,
                        context=context,
                        provider_arguments=arguments,
                    )
                finally:
                    with _ACTIVE_LOCK:
                        _ACTIVE_CALLS.pop(context.invocation_id, None)
            except ToolExecutionError:
                raise
            except Exception as exc:
                error = _exception_error(exc)
                details = error.details
                raw_cost = details.pop("cost_entries", ())
                raw_observations = details.pop("observations", ())
                raw_coverage = details.pop("coverage_delta", ())
                cost_entries = tuple(raw_cost) if isinstance(raw_cost, (list, tuple)) else ()
                observations = tuple(raw_observations) if isinstance(raw_observations, (list, tuple)) else ()
                coverage_delta = tuple(raw_coverage) if isinstance(raw_coverage, (list, tuple)) else ()
                raise ToolExecutionError(
                    error.code,
                    outcome=ExecutionOutcome(
                        observations=observations,
                        coverage_delta=coverage_delta,
                        cost_entries=cost_entries,
                        result={"error": error.as_dict()},
                    ),
                ) from None

        return invoke

    def _provider_facts(
        self,
        payload: Mapping[str, Any],
        capability_id: str,
        context: ExtensionInvocation,
        result: Any,
        provider_arguments: Mapping[str, Any],
        *,
        failed: bool,
    ) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
        """Project Provider ABI output into 041 typed facts, never raw ABI coverage.

        Provider coverage and 043 CoverageObservation are different contracts.  A
        successful measured partition requires valid measurement identity.  If the
        ABI cannot prove that identity (or semantic processing did not succeed), the
        actual frames are retained in the failed partition instead of being promoted
        to inspected/measured coverage.
        """

        coverage = payload.get("coverage")
        arguments = provider_arguments
        manifest = arguments.get("actual_input_manifest")
        if not isinstance(coverage, Mapping) or not isinstance(manifest, Mapping):
            return (), ()
        timing = manifest.get("timing") if isinstance(manifest.get("timing"), Mapping) else {}
        window = copy.deepcopy(context.coverage_intent.get("window") or {
            "t_start": 0.0,
            "t_end": float(timing.get("measured_duration_s") or 0.0),
            "timebase_id": timing.get("timebase_id"),
            "timebase_version": timing.get("timebase_version"),
        })
        if not window.get("timebase_id") or not window.get("timebase_version"):
            return (), ()
        descriptor = ToolDescriptor(**self._providers[capability_id].descriptor_data)
        observation_id = f"obs_{context.invocation_id.removeprefix('call_')}"
        coverage_id = f"cov_{context.invocation_id.removeprefix('call_')}"
        evidence = {"kind": "observation", "id": observation_id}
        validity_block = payload.get("validity") if isinstance(payload.get("validity"), Mapping) else {}
        validity = str(validity_block.get("state") or "unknown")
        if validity not in {"valid", "invalid", "unknown"}:
            validity = "unknown"
        semantic_status = str(coverage.get("semantic_status") or "unknown")
        measurement_validity = str(coverage.get("measurement_validity") or validity)
        if measurement_validity not in {"valid", "invalid", "not_applicable", "unknown"}:
            measurement_validity = "unknown"
        measurement_ids = list(coverage.get("measurement_ids") or ())
        declared_partition = str(coverage.get("partition") or "failed")
        if failed:
            partition = "failed"
        elif declared_partition == "measured" and measurement_validity == "valid" and measurement_ids:
            partition = "measured"
        elif declared_partition in {"inspected", "sampled"} and semantic_status == "succeeded":
            partition = declared_partition
        elif declared_partition == "indexed" and semantic_status in {"succeeded", "not_applicable"}:
            partition = "indexed"
        else:
            partition = "failed"
        provenance = payload.get("provenance") if isinstance(payload.get("provenance"), Mapping) else {}
        artifact = provenance.get("request_response_manifest_ref")
        artifact_refs = (
            [{"kind": "artifact", "id": str(artifact["artifact_id"])}]
            if isinstance(artifact, Mapping) and artifact.get("artifact_id") else []
        )
        observation = {
            "evidence": evidence,
            "observation_type": "tool_output",
            "source_id": str(timing.get("source_id") or "unknown"),
            "content_hash": None,
            "validity": validity,
            "semantic_status": semantic_status,
            "typed_payload": copy.deepcopy(result) if isinstance(result, Mapping) else {
                "status": str(payload.get("status") or "unknown"),
                "reason_code": payload.get("reason_code"),
            },
            "artifact_refs": artifact_refs,
        }
        frames = {
            str((frame.get("frame_artifact_ref") or {}).get("artifact_id")): frame
            for frame in manifest.get("frames", ())
            if isinstance(frame, Mapping)
        }
        times = list(coverage.get("actual_timestamps") or ())
        refs = list(coverage.get("source_frame_refs") or ())
        timestamps = []
        for index, (timestamp, ref) in enumerate(zip(times, refs, strict=False)):
            frame = frames.get(str(ref))
            if frame is None:
                continue
            timestamps.append({
                "t": timestamp,
                "frame_no": frame.get("presentation_index", index),
                "observation_id": observation_id,
            })
        points = sorted(float(item["t"]) for item in timestamps)
        max_gap = float(window["t_end"]) - float(window["t_start"])
        if points:
            gaps = [points[0] - float(window["t_start"])]
            gaps.extend(right - left for left, right in zip(points, points[1:], strict=False))
            gaps.append(float(window["t_end"]) - points[-1])
            max_gap = max(gaps)
        record = {
            "coverage_id": coverage_id,
            "question_id": context.question_id,
            "window": window,
            "timestamps": timestamps,
            "max_gap_s": max_gap,
            "roi": copy.deepcopy(context.coverage_intent.get("roi")),
            "modality": str(coverage.get("modality") or "visual"),
            "method": descriptor.method_ref,
            "partition": partition,
            "semantic_status": semantic_status,
            "measurement_validity": measurement_validity,
            "evidence_refs": [evidence],
            "record_status": "committed",
            "supersedes": [],
            "derivation": "tool_result",
        }
        return (observation,), (record,)

    def _outcome(
        self,
        response: Any,
        capability_id: str,
        invocation_id: str,
        *,
        context: ExtensionInvocation | None = None,
        provider_arguments: Mapping[str, Any] | None = None,
    ) -> ExecutionOutcome:
        payload = _mapping(response)
        status = str(payload.get("status") or "succeeded")
        entries = self._cost_entries(payload, capability_id, invocation_id)
        result = copy.deepcopy(payload.get("result", payload.get("output")))
        if result is None and "result" not in payload and "output" not in payload:
            result = {
                key: copy.deepcopy(value)
                for key, value in payload.items()
                if key not in {
                    "observations", "coverage_delta", "cost_entries", "usage", "budget_left",
                    "money", "status", "health", "certified_eligible", "provider_attestation",
                }
            }
        observations = tuple(copy.deepcopy(payload.get("observations") or ()))
        coverage_delta = tuple(copy.deepcopy(payload.get("coverage_delta") or ()))
        if not observations and not coverage_delta and context is not None:
            observations, coverage_delta = self._provider_facts(
                payload,
                capability_id,
                context,
                result,
                provider_arguments or {},
                failed=status != "succeeded",
            )
        if status != "succeeded":
            reason = str(payload.get("reason_code") or status)
            code = {
                "cancelled": "invocation_cancelled",
                "user_cancelled": "invocation_cancelled",
                "timeout": "provider_timeout",
                "provider_timeout": "provider_timeout",
                "revoked": "provider_withdrawn",
                "provider_withdrawn": "provider_withdrawn",
                "provider_revoked": "provider_withdrawn",
                "unavailable": "provider_unavailable",
                "provider_unavailable": "provider_unavailable",
                "invalid_output": "provider_output_invalid",
                "invalid_provenance": "provider_output_invalid",
            }.get(reason, "provider_failed")
            raise ExtensionError(code, details={
                "cost_entries": entries,
                "observations": observations,
                "coverage_delta": coverage_delta,
            })
        cost = payload.get("cost") if isinstance(payload.get("cost"), Mapping) else {}
        budget_left = payload.get("budget_left", cost.get("budget_left"))
        if isinstance(budget_left, Mapping) and "media_decode_s" in budget_left:
            # T017 has no media-decode budget dimension; null is an explicit unknown,
            # never a zero or a silently dropped known value.
            budget_left = None
        return ExecutionOutcome(
            observations=observations,
            coverage_delta=coverage_delta,
            cost_entries=entries,
            budget_left=copy.deepcopy(budget_left),
            money=copy.deepcopy(payload.get("money", cost.get("money"))),
            result=result,
        )

    @staticmethod
    def _usage(value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        if not isinstance(value, Mapping):
            raise ExtensionError("provider_output_invalid")
        from .budget import DIMENSIONS

        unsupported = set(value) - set(DIMENSIONS) - {"unknown_dimensions"}
        if unsupported:
            raise ExtensionError(
                "unsupported_usage_dimension",
                details={"dimensions": sorted(str(item) for item in unsupported)},
            )
        unknown = set(value.get("unknown_dimensions") or ())
        if not unknown <= set(DIMENSIONS):
            raise ExtensionError("provider_output_invalid")
        result: dict[str, Any] = {}
        for dimension in DIMENSIONS:
            supplied = value.get(dimension) if dimension in value else None
            if supplied is None:
                unknown.add(dimension)
            elif isinstance(supplied, bool) or not isinstance(supplied, (int, float)) \
                    or not math.isfinite(float(supplied)) or supplied < 0:
                raise ExtensionError("provider_output_invalid")
            result[dimension] = supplied
        for dimension in unknown:
            if result[dimension] is not None:
                raise ExtensionError("provider_output_invalid")
        result["unknown_dimensions"] = [name for name in DIMENSIONS if name in unknown]
        return result

    def _cost_entries(self, payload: Mapping[str, Any], capability_id: str, invocation_id: str) -> tuple[dict[str, Any], ...]:
        raw = payload.get("cost_entries")
        cost = payload.get("cost") if isinstance(payload.get("cost"), Mapping) else {}
        raw_usage = payload.get("usage", cost.get("usage"))
        if raw is None and raw_usage is None:
            return ()
        if raw is None:
            if not isinstance(raw_usage, Mapping):
                raise ExtensionError("provider_output_invalid")
            split = copy.deepcopy(dict(raw_usage))
            has_decode = "media_decode_s" in split
            decode = split.pop("media_decode_s", None) if has_decode else None
            usage = self._usage(split)
            if usage is None:
                return ()
            kind = "indirect_model" if usage.get("model_calls") else "tool"
            entries = [{
                "entry_id": f"cost_{invocation_id}_tool_{uuid.uuid4().hex}",
                "kind": kind,
                "capability_id": capability_id,
                "model_profile_id": payload.get("model_profile_id"),
                "prompt_version": payload.get("prompt_version"),
                "usage": usage,
            }]
            if has_decode:
                # Provider ABI v1 reports wall_s for the whole invocation and a
                # media_decode_s component.  T017 has only wall_s, so split the
                # measured wall into media + other wall without double counting.
                wall = usage.get("wall_s")
                other_wall = (
                    wall - decode
                    if wall is not None and decode is not None and wall >= decode
                    else None
                )
                usage["wall_s"] = other_wall
                usage["unknown_dimensions"] = [
                    name for name in usage["unknown_dimensions"] if name != "wall_s"
                ]
                if other_wall is None and "wall_s" not in usage["unknown_dimensions"]:
                    usage["unknown_dimensions"].append("wall_s")
                decoded_frames = usage.get("decoded_frames")
                usage["decoded_frames"] = 0
                usage["unknown_dimensions"] = [
                    name for name in usage["unknown_dimensions"] if name != "decoded_frames"
                ]
                media_usage = self._usage({
                    "model_calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    # Decode CPU is not separately measured by ABI v1; keep it
                    # unknown instead of claiming a real zero.
                    "cpu_s": None,
                    "wall_s": decode,
                    "decoded_frames": decoded_frames,
                    "storage_bytes": 0,
                })
                entries.append({
                    "entry_id": f"cost_{invocation_id}_decode_{uuid.uuid4().hex}",
                    "kind": "media_decode",
                    "capability_id": capability_id,
                    "model_profile_id": None,
                    "prompt_version": None,
                    "usage": media_usage,
                })
            return tuple(entries)
        if not isinstance(raw, (list, tuple)):
            raise ExtensionError("provider_output_invalid")
        result = []
        for item in raw:
            if not isinstance(item, Mapping):
                raise ExtensionError("provider_output_invalid")
            entry = copy.deepcopy(dict(item))
            usage = self._usage(entry.get("usage"))
            if usage is None:
                raise ExtensionError("provider_output_invalid")
            entry["usage"] = usage
            entry.setdefault("capability_id", capability_id)
            entry.setdefault("model_profile_id", None)
            entry.setdefault("prompt_version", None)
            if not isinstance(entry.get("entry_id"), str) or not isinstance(entry.get("kind"), str):
                raise ExtensionError("provider_output_invalid")
            result.append(entry)
        return tuple(result)

    # ------------------------------------------------------------------ cancel / emergency withdrawal
    def cancel(self, invocation_id: str) -> dict[str, Any]:
        with _ACTIVE_LOCK:
            active = _ACTIVE_CALLS.get(invocation_id)
        if active is None:
            return {"invocation_id": invocation_id, "status": "not_active"}
        active.runtime.cancel(invocation_id)
        return {"invocation_id": invocation_id, "status": "cancel_requested"}

    def emergency_withdraw(
        self,
        *,
        provider_id: str | None = None,
        capability_id: str | None = None,
        version: str | None = None,
        reason: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        if capability_id is not None:
            with self._lock:
                if capability_id not in self._providers:
                    raise ExtensionError("capability_not_found")
                entry = self._providers[capability_id]
                provider_id, entry_version = self._provider_identity(entry)
                version = version or entry_version
        if not provider_id:
            raise ValueError("provider_id or capability_id is required")
        localized = dict(reason or EXTENSION_ERROR_MESSAGES["provider_withdrawn"])
        if not localized.get("zh") or not localized.get("en"):
            raise ValueError("withdrawal reason requires zh and en")
        from panoptes.providers.security import revoke_provider

        # RevocationRegistry is process-global and notifies licensed sandboxes before
        # any new catalog operation can proceed.  ProviderRuntime cancellation below
        # covers ABI transports that are not PythonProviderSandbox handles.
        revoke_provider(provider_id, version=version)
        cancelled: list[str] = []
        with _ACTIVE_LOCK:
            active = [
                (invocation_id, call)
                for invocation_id, call in _ACTIVE_CALLS.items()
                if call.provider_id == provider_id
            ]
        for invocation_id, call in active:
            try:
                call.runtime.cancel(invocation_id)
                cancelled.append(invocation_id)
            except Exception:
                # Revocation remains effective even if one transport's best-effort
                # cancellation hook fails; the sandbox listener is independent.
                continue
        return {
            "provider_id": provider_id,
            "capability_id": capability_id,
            "version": version,
            "status": "withdrawn",
            "reason": {"zh": localized["zh"], "en": localized["en"]},
            "detail_zh": localized["zh"],
            "detail_en": localized["en"],
            "cancelled_invocation_ids": sorted(cancelled),
        }

    def close(self) -> None:
        with self._lock:
            entries = tuple(self._providers.values())
        for entry in entries:
            close = getattr(entry.runtime, "close", None)
            if callable(close):
                close()


__all__ = [
    "EXTENSION_ERROR_MESSAGES",
    "ExtensionCatalog",
    "ExtensionError",
    "ExtensionInvocation",
    "ExtensionToolDescriptor",
    "bind_invocation",
    "descriptor_available",
    "ensure_descriptor_active",
]
