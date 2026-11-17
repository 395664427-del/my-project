"""Provider ABI runtime, sidecar seam and capability registry.

The runtime is deliberately transport-agnostic.  A real signed/sandboxed sidecar
implements ``SidecarTransport``; the sandbox owner controls process execution,
minimum environment, paths and resource limits.  This module owns typed ABI
validation, admission, cooperative cancellation, cost/coverage/validity truth and
late-result isolation.  It never turns provider failure into an empty detection.

Only an explicitly named offline fake may set ``is_real=False``.  Such a transport
is accepted solely for ``purpose=evaluation`` and its result can never produce a
real-provider attestation or enter a certified/production merge.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError as PydanticValidationError

from ..media.source_frames import SourceFrameLocatorManifest
from .manifest import (
    ClaimSupportError,
    ProviderCapability,
    ProviderManifest,
    capability_schemas,
    required_claim_support,
    validate_claim_evidence,
)

ABI_VERSION = "1.0.0"
DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes", "media_decode_s",
)
Purpose = Literal["production", "evaluation", "certified"]
_SECRET_KEYS = re.compile(
    r"(?:api[_-]?key|access[_-]?token|auth(?:orization)?|password|passwd|secret|credential|private[_-]?key)",
    re.IGNORECASE,
)
_REASONS = {
    "provider_unavailable": ("Provider 不可用，未获得测量结果。", "The provider is unavailable; no measurement was obtained."),
    "provider_timeout": ("Provider 调用超时，未获得完整结果。", "The provider call timed out; no complete result was obtained."),
    "provider_error": ("Provider 调用失败，未获得有效结果。", "The provider call failed; no valid result was obtained."),
    "invalid_output": ("Provider 输出不符合 typed schema，已拒绝合并。", "Provider output violated its typed schema and was rejected."),
    "invalid_provenance": ("Provider 执行 provenance 不一致，已拒绝合并。", "Provider execution provenance was inconsistent and rejected."),
    "measurement_invalid": ("Provider 明确报告本次测量无效，不能作为有效测量合并。", "The provider marked this measurement invalid; it cannot merge as valid evidence."),
    "budget_exceeded": ("本次 Provider 请求超出已声明预算。", "The provider request exceeded its declared budget."),
    "user_cancelled": ("调用已取消；迟到结果不会合并。", "The call was cancelled; a late result will not be merged."),
    "cancelled": ("调用已取消；迟到结果不会合并。", "The call was cancelled; a late result will not be merged."),
}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _unknown_usage() -> dict[str, Any]:
    return {**{dimension: None for dimension in DIMENSIONS}, "unknown_dimensions": list(DIMENSIONS)}


def _number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and value >= 0
    )


def _normalize_usage(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) - set(DIMENSIONS) - {"unknown_dimensions"}:
        raise ProviderValidationError("invalid_usage")
    unknown = value.get("unknown_dimensions", [])
    if not isinstance(unknown, (list, tuple)) or any(item not in DIMENSIONS for item in unknown) \
            or len(set(unknown)) != len(unknown):
        raise ProviderValidationError("invalid_usage")
    unknown_set = set(unknown)
    result: dict[str, Any] = {}
    for dimension in DIMENSIONS:
        if dimension not in value:
            raise ProviderValidationError("invalid_usage")
        number = value[dimension]
        if number is not None and not _number(number):
            raise ProviderValidationError("invalid_usage")
        if (number is None) != (dimension in unknown_set):
            raise ProviderValidationError("usage_unknown_mismatch")
        result[dimension] = number
    result["unknown_dimensions"] = [item for item in DIMENSIONS if item in unknown_set]
    return result


def _money(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != {"amount", "currency"}:
        raise ProviderValidationError("invalid_money")
    amount, currency = value["amount"], value["currency"]
    if amount is not None and not _number(amount):
        raise ProviderValidationError("invalid_money")
    if currency is not None and (not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
        raise ProviderValidationError("invalid_money")
    return {"amount": amount, "currency": currency}


class ProviderValidationError(ValueError):
    """Safe typed-contract rejection; raw arguments and sidecar text are never echoed."""

    def __init__(self, code: str, *, field_errors: list[dict[str, Any]] | None = None):
        self.code = code
        self.field_errors = field_errors or []
        super().__init__(code)


class ProviderAdmissionError(ValueError):
    """Lifecycle/evaluation isolation rejection."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RequestBudget:
    timeout_s: float | None = None
    max_usage: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.timeout_s is not None and (not _number(self.timeout_s) or self.timeout_s <= 0):
            raise ValueError("timeout_s must be positive")
        if not isinstance(self.max_usage, Mapping):
            raise ValueError("max_usage must be a mapping")
        for dimension, value in self.max_usage.items():
            if dimension not in DIMENSIONS or not _number(value):
                raise ValueError("invalid max_usage")
        object.__setattr__(self, "max_usage", copy.deepcopy(dict(self.max_usage)))

    def to_dict(self) -> dict[str, Any]:
        return {"timeout_s": self.timeout_s, "max_usage": copy.deepcopy(dict(self.max_usage))}


class CancellationToken:
    """Cooperative cancellation shared with sandbox transports."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason = "cancelled"
        self._callbacks: list[Callable[[], None]] = []

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        return self._reason

    def is_set(self) -> bool:
        return self._event.is_set()

    def add_callback(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if self._event.is_set():
                callback()
                return
            self._callbacks.append(callback)

    def cancel(self, reason: str = "cancelled") -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._reason = reason if re.fullmatch(r"[a-z][a-z0-9_]{1,63}", reason) else "cancelled"
            self._event.set()
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                # Cancellation remains effective even if transport cleanup fails.
                pass


@dataclass(frozen=True)
class ProviderRequest:
    invocation_id: str
    tenant_id: str
    user_id: str
    question_id: str
    arguments: Mapping[str, Any]
    idempotency_key: str
    purpose: Purpose = "production"
    budget: RequestBudget = field(default_factory=RequestBudget)
    coverage_intent: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in ("invocation_id", "tenant_id", "user_id", "question_id", "idempotency_key"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} is required")
        if self.purpose not in {"production", "evaluation", "certified"}:
            raise ValueError("invalid provider invocation purpose")
        if not isinstance(self.arguments, Mapping) or not isinstance(self.coverage_intent, Mapping):
            raise ValueError("arguments and coverage_intent must be mappings")
        if not isinstance(self.budget, RequestBudget):
            raise ValueError("budget must be RequestBudget")
        object.__setattr__(self, "arguments", copy.deepcopy(dict(self.arguments)))
        object.__setattr__(self, "coverage_intent", copy.deepcopy(dict(self.coverage_intent)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "abi_version": ABI_VERSION,
            "invocation_id": self.invocation_id,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "question_id": self.question_id,
            "arguments": copy.deepcopy(dict(self.arguments)),
            "idempotency_key": self.idempotency_key,
            "purpose": self.purpose,
            "budget": self.budget.to_dict(),
            "coverage_intent": copy.deepcopy(dict(self.coverage_intent)),
        }


class SidecarTransport(Protocol):
    """Real sidecar seam implemented by the sandbox/process owner."""

    def invoke(self, request: Mapping[str, Any], *, cancellation: CancellationToken) -> Mapping[str, Any]: ...

    def cancel(self) -> None: ...


@dataclass(frozen=True)
class CapabilityGap:
    capability: ProviderCapability | str
    code: str
    required_provider_kind: str
    required_claim_support: Mapping[str, str]
    message: Mapping[str, str]
    alternatives: tuple[Mapping[str, str], ...]
    not_satisfied_by: tuple[str, ...] = ("closed_set_labels", "generic_embeddings", "static_contact")

    def to_dict(self) -> dict[str, Any]:
        capability = self.capability.value if isinstance(self.capability, ProviderCapability) else self.capability
        return {
            "code": self.code,
            "capability": capability,
            "capability_id": self.capability.capability_id if isinstance(self.capability, ProviderCapability) else self.capability,
            "required_provider_kind": self.required_provider_kind,
            "required_claim_support": copy.deepcopy(dict(self.required_claim_support)),
            "message": copy.deepcopy(dict(self.message)),
            "alternatives": copy.deepcopy(list(self.alternatives)),
            "not_satisfied_by": list(self.not_satisfied_by),
            "certified_eligible": False,
        }


class CapabilityGapError(ValueError):
    def __init__(self, gap: CapabilityGap):
        self.gap = gap
        super().__init__(f"{gap.code}:{gap.to_dict()['capability_id']}")


def capability_gap(
    capability: ProviderCapability | str,
    *,
    code: str = "provider_missing",
) -> CapabilityGap:
    item = ProviderCapability(capability)
    labels = {
        ProviderCapability.REFERRING_OPEN_VOCABULARY: ("开放词汇对象定位", "referring/open-vocabulary object grounding"),
        ProviderCapability.CROSS_FRAME_ASSOCIATION: ("跨帧对象关联", "cross-frame object association"),
        ProviderCapability.INTERACTION_MEASUREMENT: ("明确对象对的交互测量", "explicit object-pair interaction measurement"),
        ProviderCapability.VISUAL_QUALITY: ("遮挡与视野质量", "occlusion and field-of-view quality"),
    }[item]
    return CapabilityGap(
        capability=item,
        code=code,
        required_provider_kind=item.provider_kind,
        required_claim_support=required_claim_support(item),
        message={
            "zh": f"缺少已部署并通过相应准入门真实 Provider：{labels[0]}。不能用闭集标签、通用嵌入或静态接触代替。",
            "en": f"No deployed real provider satisfies the admission gates for {labels[1]}. Closed-set labels, generic embeddings or static contact are not substitutes.",
        },
        alternatives=(
            {
                "zh": f"部署类型为 {item.provider_kind} 的真实 sidecar，完成许可、签名、沙箱与相应质量门后重试。",
                "en": f"Deploy a real {item.provider_kind} sidecar and retry after license, signature, sandbox and applicable quality gates pass.",
            },
            {
                "zh": "保留显式能力缺口；如使用较浅证据，必须声明其不能支持所需结论。",
                "en": "Retain the explicit capability gap; any shallower evidence must declare that it cannot support the requested claim.",
            },
        ),
    )


@dataclass(frozen=True)
class ProviderResult:
    status: Literal["succeeded", "failed", "cancelled", "unavailable"]
    reason_code: str | None
    output: Mapping[str, Any] | None
    coverage: Mapping[str, Any]
    validity: Mapping[str, Any]
    usage: Mapping[str, Any]
    money: Mapping[str, Any]
    budget_left: Mapping[str, Any]
    provenance: Mapping[str, Any]
    execution_kind: str
    admission: str
    merge_scope: str
    certified_eligible: bool
    late_result_rejected: bool = False

    @property
    def controlled_baseline_eligible(self) -> bool:
        return False

    def provider_attestation(self) -> dict[str, Any]:
        """043 ProviderAttestation; offline fakes and failed calls fail closed."""

        if self.status != "succeeded" or self.execution_kind != "real_sidecar" \
                or self.provenance.get("synthetic") is not False \
                or self.provenance.get("real_call_count", 0) < 1:
            raise ProviderAdmissionError("offline_fake_or_nonreal_result_cannot_produce_real_attestation")
        return {
            "provider_manifest_ref": self.provenance["provider_manifest_ref"],
            "provider_version": self.provenance["provider_version"],
            "implementation_digest": self.provenance["implementation_digest"],
            "admission": self.admission,
            "real_call_count": self.provenance["real_call_count"],
            "mock_call_count": 0,
            "request_response_manifest_ref": copy.deepcopy(self.provenance["request_response_manifest_ref"]),
        }

    def assert_claim(
        self,
        manifest: ProviderManifest,
        claim: str,
        *,
        certified: bool = False,
    ) -> Mapping[str, Any]:
        if certified and not self.certified_eligible:
            raise ClaimSupportError(claim, "result is not eligible for a certified claim")
        if self.status != "succeeded" or self.output is None or self.merge_scope == "none":
            raise ClaimSupportError(claim, "no mergeable provider result")
        evidence = self.output.get("claim_evidence", {}).get(claim)
        return validate_claim_evidence(manifest, claim, evidence)

    def cost_entry(self) -> dict[str, Any]:
        """A single provider-tool cost entry; unknown dimensions stay null."""

        return {
            "kind": "tool",
            "capability_id": self.provenance["capability_id"],
            "model_profile_id": None,
            "prompt_version": None,
            "usage": copy.deepcopy(dict(self.usage)),
            "money": copy.deepcopy(dict(self.money)),
        }

    def projection(self) -> dict[str, Any]:
        reason = _REASONS.get(self.reason_code or "", ("", ""))
        session_usage = copy.deepcopy(dict(self.usage))
        # T017 currently has seven dimensions.  A known-zero/unknown eighth
        # dimension is safely reconstructed as unknown there; non-zero decode time
        # remains visible and makes an old adapter fail rather than dropping cost.
        if session_usage.get("media_decode_s") in {0, None}:
            session_usage.pop("media_decode_s", None)
            session_usage["unknown_dimensions"] = [
                item for item in session_usage.get("unknown_dimensions", [])
                if item != "media_decode_s"
            ]
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "reason": {"zh": reason[0], "en": reason[1]} if self.reason_code else None,
            "output": copy.deepcopy(self.output),
            "result": copy.deepcopy(self.output),
            "coverage": copy.deepcopy(dict(self.coverage)),
            "validity": copy.deepcopy(dict(self.validity)),
            "usage": session_usage,
            "money": copy.deepcopy(dict(self.money)),
            "budget_left": copy.deepcopy(dict(self.budget_left)),
            "health": copy.deepcopy(self.provenance.get("health")),
            "cost": {
                "usage": copy.deepcopy(dict(self.usage)),
                "money": copy.deepcopy(dict(self.money)),
                "budget_left": copy.deepcopy(dict(self.budget_left)),
                "unknown_policy": "null_not_zero",
            },
            "provenance": copy.deepcopy(dict(self.provenance)),
            "execution_kind": self.execution_kind,
            "admission": self.admission,
            "merge_scope": self.merge_scope,
            "certified_eligible": self.certified_eligible,
            "controlled_baseline_eligible": False,
            "late_result_rejected": self.late_result_rejected,
        }


class ProviderRuntime:
    """Execute one manifest/transport pair without owning a planner or trace store."""

    def __init__(self, manifest: ProviderManifest | Mapping[str, Any], transport: SidecarTransport):
        self.manifest = manifest if isinstance(manifest, ProviderManifest) else ProviderManifest.from_dict(manifest)
        self.transport = transport
        self._closed = False
        self._active_lock = threading.Lock()
        self._active: dict[str, CancellationToken] = {}

    @property
    def _is_real(self) -> bool:
        return bool(getattr(self.transport, "is_real", True))

    def health(self) -> dict[str, Any]:
        if self._closed:
            return {
                "status": "unavailable", "reason_code": "provider_closed",
                "last_checked_at": None, "check_method": "provider.runtime",
            }
        check = getattr(self.transport, "health", None)
        if not callable(check):
            return self.manifest.invocation.health.model_dump(mode="json")
        try:
            value = check()
            if not isinstance(value, Mapping) or value.get("status") not in {"unknown", "ready", "degraded", "unavailable"}:
                raise ValueError("invalid health")
            reason = value.get("reason_code")
            if reason is not None and (not isinstance(reason, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", reason)):
                raise ValueError("invalid health reason")
            return {
                "status": value["status"],
                "reason_code": reason,
                "last_checked_at": value.get("last_checked_at"),
                "check_method": "sidecar.transport.health",
            }
        except Exception:
            return {
                "status": "unavailable", "reason_code": "health_check_failed",
                "last_checked_at": None, "check_method": "sidecar.transport.health",
            }

    def cancel(self, invocation_id: str) -> bool:
        with self._active_lock:
            token = self._active.get(invocation_id)
        if token is None:
            return False
        token.cancel("user_cancelled")
        return True

    def _cancel_transport(self) -> None:
        cancel = getattr(self.transport, "cancel", None)
        if callable(cancel):
            cancel()

    def close(self) -> None:
        """Stop accepting work and forward closure to the real transport."""

        if self._closed:
            return
        self._closed = True
        with self._active_lock:
            active = tuple(self._active.values())
        for token in active:
            token.cancel("cancelled")
        close = getattr(self.transport, "close", None)
        if callable(close):
            close()

    def _check_admission(self, request: ProviderRequest) -> None:
        if self._closed:
            raise ProviderAdmissionError("provider_closed_not_invocable")
        status = self.manifest.status
        if status == "evaluation_only" and request.purpose != "evaluation":
            raise ProviderAdmissionError("evaluation_only_requires_evaluation_sandbox")
        if status != "active" and status != "evaluation_only":
            raise ProviderAdmissionError(f"provider_status_{status}_not_invocable")
        if not self._is_real and request.purpose != "evaluation":
            raise ProviderAdmissionError("offline_fake_is_evaluation_only")
        if request.purpose == "certified" and (
            status != "active" or self.manifest.quality_gate.status != "passed" or not self._is_real
        ):
            raise ProviderAdmissionError("certified_requires_active_real_quality_gated_provider")

    def _validate_secrets(self, value: Any) -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                if isinstance(key, str) and _SECRET_KEYS.search(key):
                    raise ProviderValidationError("secrets_forbidden")
                self._validate_secrets(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._validate_secrets(item)

    def _validate_arguments(self, request: ProviderRequest) -> SourceFrameLocatorManifest:
        errors = sorted(
            Draft202012Validator(self.manifest.input_schema, format_checker=FormatChecker()).iter_errors(
                dict(request.arguments),
            ),
            key=lambda error: list(error.absolute_path),
        )
        if errors:
            raise ProviderValidationError(
                "invalid_arguments",
                field_errors=[{
                    "path": "/".join(str(part) for part in error.absolute_path),
                    "validator": str(error.validator),
                } for error in errors],
            )
        self._validate_secrets(request.arguments)
        pair = request.arguments.get("target_pair")
        if isinstance(pair, Mapping) and pair.get("left_track_id") == pair.get("right_track_id"):
            raise ProviderValidationError("target_pair_must_be_distinct")
        try:
            actual = SourceFrameLocatorManifest.model_validate(request.arguments["actual_input_manifest"])
        except (KeyError, PydanticValidationError, ValueError):
            raise ProviderValidationError("invalid_actual_input_manifest") from None
        if actual.acquisition is None or actual.acquisition.actual_input_manifest_ref is None:
            raise ProviderValidationError("actual_input_manifest_reference_required")
        if not actual.frames or actual.acquisition.model_input_frame_count < 1:
            raise ProviderValidationError("actual_model_inputs_required")
        if actual.acquisition.model_input_frame_count != len(actual.frames):
            raise ProviderValidationError("actual_input_list_count_mismatch")
        if self._is_real:
            if any(
                frame.decode_status != "decoded"
                or frame.frame_artifact_ref is None
                or frame.normalized_t_s is None
                or frame.clock_source == "synthesized_unverified"
                for frame in actual.frames
            ):
                raise ProviderValidationError("real_provider_requires_measured_decoded_source_frames")
        intent_question = request.coverage_intent.get("question_id")
        if intent_question is not None and intent_question != request.question_id:
            raise ProviderValidationError("coverage_question_mismatch")
        return actual

    def _base_provenance(self, request: ProviderRequest, *, real_calls: int, mock_calls: int) -> dict[str, Any]:
        return {
            "capability_id": self.manifest.capability_id,
            "provider_manifest_ref": f"provider://{self.manifest.provider_id}/{self.manifest.version}/manifest",
            "provider_version": self.manifest.version,
            "implementation_digest": self.manifest.implementation.digest,
            "real_call_count": real_calls,
            "mock_call_count": mock_calls,
            "synthetic": not self._is_real,
            "request_response_manifest_ref": None,
            "late_result_policy": self.manifest.invocation.cancellation.late_result_policy,
        }

    def _failure(
        self,
        request: ProviderRequest,
        status: Literal["failed", "cancelled", "unavailable"],
        reason: str,
        *,
        usage: Mapping[str, Any] | None = None,
        provenance: Mapping[str, Any] | None = None,
        late_result_rejected: bool = False,
        health: Mapping[str, Any] | None = None,
    ) -> ProviderResult:
        actual_ref = None
        try:
            actual_ref = request.arguments["actual_input_manifest"]["acquisition"]["actual_input_manifest_ref"]
        except (KeyError, TypeError):
            pass
        coverage = {
            "partition": "failed",
            "question_id": request.question_id,
            "modality": "visual",
            "actual_timestamps": [],
            "source_frame_refs": [],
            "actual_input_manifest_ref": copy.deepcopy(actual_ref),
            "max_gap_s": None,
            "roi": None,
            "semantic_status": "failed",
            "measurement_validity": "unknown",
        }
        base_provenance = self._base_provenance(
            request,
            real_calls=0 if not self._is_real else int(bool(provenance and provenance.get("real_call_count"))),
            mock_calls=0,
        )
        if provenance:
            base_provenance.update(copy.deepcopy(dict(provenance)))
        base_provenance["health"] = copy.deepcopy(health or self.health())
        return ProviderResult(
            status=status,
            reason_code=reason,
            output=None,
            coverage=coverage,
            validity={"state": "invalid", "reason_code": reason},
            usage=copy.deepcopy(dict(usage or _unknown_usage())),
            money={"amount": None, "currency": None},
            budget_left={dimension: None for dimension in DIMENSIONS},
            provenance=base_provenance,
            execution_kind="real_sidecar" if self._is_real else "offline_fake",
            admission=self.manifest.status,
            merge_scope="none",
            certified_eligible=False,
            late_result_rejected=late_result_rejected,
        )

    def _validate_response(
        self,
        request: ProviderRequest,
        response: Any,
        actual: SourceFrameLocatorManifest,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        expected_envelope = {
            "abi_version", "invocation_id", "status", "output", "coverage",
            "validity", "usage", "money", "execution",
        }
        if not isinstance(response, Mapping) or set(response) != expected_envelope \
                or response.get("abi_version") != ABI_VERSION \
                or response.get("invocation_id") != request.invocation_id \
                or response.get("status") != "succeeded":
            raise ProviderValidationError("invalid_output")
        output = response.get("output")
        errors = list(Draft202012Validator(self.manifest.output_schema).iter_errors(output))
        if errors:
            raise ProviderValidationError("invalid_output")
        coverage = response.get("coverage")
        if not isinstance(coverage, Mapping):
            raise ProviderValidationError("invalid_output")
        required = {
            "partition", "question_id", "modality", "actual_timestamps", "source_frame_refs",
            "actual_input_manifest_ref", "max_gap_s", "roi", "semantic_status", "measurement_validity",
        }
        if set(coverage) != required or coverage["question_id"] != request.question_id:
            raise ProviderValidationError("invalid_output")
        if coverage["partition"] != self.manifest.coverage_semantics.partition \
                or coverage["modality"] not in self.manifest.coverage_semantics.modalities \
                or coverage["semantic_status"] not in {"succeeded", "failed", "unknown", "not_applicable"}:
            raise ProviderValidationError("invalid_output")
        if self.manifest.coverage_semantics.roi_policy == "required" and coverage["roi"] is None:
            raise ProviderValidationError("invalid_output")
        times = coverage["actual_timestamps"]
        refs = coverage["source_frame_refs"]
        if not isinstance(times, list) or not times or any(not _number(item) for item in times):
            raise ProviderValidationError("invalid_output")
        if not isinstance(refs, list) or len(refs) != len(times) \
                or any(not isinstance(item, str) or not item for item in refs):
            raise ProviderValidationError("invalid_output")
        if any(right < left for left, right in zip(times, times[1:], strict=False)):
            raise ProviderValidationError("invalid_output")
        expected_gap = max((right - left for left, right in zip(times, times[1:], strict=False)), default=0.0)
        if not _number(coverage["max_gap_s"]) or not math.isclose(coverage["max_gap_s"], expected_gap, abs_tol=1e-6):
            raise ProviderValidationError("invalid_output")
        known_refs = {
            frame.frame_artifact_ref.artifact_id: frame.normalized_t_s
            for frame in actual.frames if frame.frame_artifact_ref
        }
        if any(ref not in known_refs for ref in refs):
            raise ProviderValidationError("invalid_output")
        for ref, timestamp in zip(refs, times, strict=True):
            expected_time = known_refs[ref]
            if expected_time is None or not math.isclose(timestamp, expected_time, abs_tol=1e-6):
                raise ProviderValidationError("invalid_output")
        self._validate_output_semantics(request, output, known_refs)
        if coverage["actual_input_manifest_ref"] != actual.acquisition.actual_input_manifest_ref.model_dump(mode="json"):
            raise ProviderValidationError("invalid_output")
        if coverage["measurement_validity"] not in self.manifest.validity_semantics.measurement_validity_values:
            raise ProviderValidationError("invalid_output")
        validity = response.get("validity")
        if not isinstance(validity, Mapping) or set(validity) != {"state", "reason_code"} \
                or validity["state"] not in {"valid", "invalid", "not_applicable", "unknown"}:
            raise ProviderValidationError("invalid_output")
        usage = _normalize_usage(response.get("usage"))
        money = _money(response.get("money"))
        return copy.deepcopy(dict(output)), copy.deepcopy(dict(coverage)), usage, money

    def _validate_output_semantics(
        self,
        request: ProviderRequest,
        output: Mapping[str, Any],
        known_frames: Mapping[str, float | None],
    ) -> None:
        """Bind typed output to the requested query/pair and exact measured frames."""

        capability = next(
            (item for item in ProviderCapability if item.capability_id == self.manifest.capability_id),
            None,
        )
        if capability == ProviderCapability.INTERACTION_MEASUREMENT:
            for measurement in output["measurements"]:
                if measurement["target_pair"] != request.arguments["target_pair"]:
                    raise ProviderValidationError("invalid_output")
        elif capability == ProviderCapability.REFERRING_OPEN_VOCABULARY:
            for instance in output["instances"]:
                if instance["query"] != request.arguments["query"]:
                    raise ProviderValidationError("invalid_output")
        elif capability == ProviderCapability.CROSS_FRAME_ASSOCIATION:
            allowed_tracklets = {item["tracklet_id"] for item in request.arguments["tracklets"]}
            for association in output["tracklets"]:
                if not set(association["source_tracklet_ids"]) <= allowed_tracklets:
                    raise ProviderValidationError("invalid_output")

        def visit(value: Any) -> None:
            if isinstance(value, Mapping):
                if "source_frame_ref" in value:
                    ref = value["source_frame_ref"]
                    if ref not in known_frames:
                        raise ProviderValidationError("invalid_output")
                    if "t" in value:
                        expected = known_frames[ref]
                        if expected is None or not _number(value["t"]) \
                                or not math.isclose(value["t"], expected, abs_tol=1e-6):
                            raise ProviderValidationError("invalid_output")
                if "source_frame_refs" in value:
                    refs = value["source_frame_refs"]
                    if not isinstance(refs, list) or any(ref not in known_frames for ref in refs):
                        raise ProviderValidationError("invalid_output")
                for item in value.values():
                    visit(item)
            elif isinstance(value, list):
                for item in value:
                    visit(item)
            elif isinstance(value, float) and not math.isfinite(value):
                raise ProviderValidationError("invalid_output")

        visit(output)

    def _execution_provenance(self, response: Mapping[str, Any], request_payload: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(response, Mapping):
            raise ProviderValidationError("invalid_provenance")
        execution = response.get("execution")
        if not isinstance(execution, Mapping) or set(execution) != {"kind", "synthetic", "request_response_manifest_ref"}:
            raise ProviderValidationError("invalid_provenance")
        expected_kind = "real_sidecar" if self._is_real else "offline_fake"
        if execution["kind"] != expected_kind or execution["synthetic"] is self._is_real:
            raise ProviderValidationError("invalid_provenance")
        output = response.get("output")
        if not isinstance(output, Mapping) or output.get("synthetic") is not execution["synthetic"]:
            raise ProviderValidationError("invalid_provenance")
        transport_digest = getattr(self.transport, "implementation_digest", self.manifest.implementation.digest)
        if transport_digest != self.manifest.implementation.digest:
            raise ProviderValidationError("invalid_provenance")
        artifact = execution["request_response_manifest_ref"]
        if not isinstance(artifact, Mapping) or not {"artifact_id", "kind", "sha256"} <= set(artifact):
            raise ProviderValidationError("invalid_provenance")
        if not artifact["artifact_id"] or not artifact["kind"] \
                or not isinstance(artifact["sha256"], str) \
                or not re.fullmatch(r"[A-Fa-f0-9]{64}", artifact["sha256"]):
            raise ProviderValidationError("invalid_provenance")
        try:
            request_hash = _digest(request_payload)
            response_hash = _digest(response)
        except (TypeError, ValueError):
            raise ProviderValidationError("invalid_provenance") from None
        return {
            "kind": execution["kind"],
            "implementation_digest": transport_digest,
            "request_sha256": request_hash,
            "response_sha256": response_hash,
            "request_response_manifest_ref": copy.deepcopy(dict(artifact)),
            "real_call_count": 1 if self._is_real else 0,
            "mock_call_count": 0 if self._is_real else 1,
            "synthetic": not self._is_real,
        }

    def invoke(
        self,
        request: ProviderRequest,
        *,
        cancellation: CancellationToken | None = None,
    ) -> ProviderResult:
        if not isinstance(request, ProviderRequest):
            raise ProviderValidationError("invalid_provider_request")
        self._check_admission(request)
        actual = self._validate_arguments(request)
        token = cancellation or CancellationToken()
        token.add_callback(self._cancel_transport)
        health = self.health()
        if health["status"] == "unavailable":
            return self._failure(request, "unavailable", "provider_unavailable", health=health)
        if token.cancelled:
            return self._failure(request, "cancelled", token.reason, health=health)

        budget = request.budget
        if budget.timeout_s is None:
            budget = RequestBudget(
                timeout_s=self.manifest.invocation.timeout_s,
                max_usage=budget.max_usage,
            )
            request = replace(request, budget=budget)
        decoded_limit = budget.max_usage.get("decoded_frames")
        if decoded_limit is not None and actual.acquisition.model_input_frame_count > decoded_limit:
            return self._failure(request, "failed", "budget_exceeded", health=health)
        for dimension in ("wall_s", "decoded_frames"):
            declared = self.manifest.card.cost.wall_s if dimension == "wall_s" else self.manifest.card.cost.frames
            limit = budget.max_usage.get(dimension)
            if limit is not None and declared is not None and declared > limit:
                return self._failure(request, "failed", "budget_exceeded", health=health)

        payload = {
            **request.to_dict(),
            "capability_id": self.manifest.capability_id,
            "provider_id": self.manifest.provider_id,
            "provider_version": self.manifest.version,
        }
        with self._active_lock:
            self._active[request.invocation_id] = token
        started = time.monotonic()
        response: Mapping[str, Any] | None = None
        attempt_provenance = self._base_provenance(
            request,
            real_calls=1 if self._is_real else 0,
            mock_calls=0 if self._is_real else 1,
        )
        attempt_provenance["request_sha256"] = _digest(payload)
        try:
            response = self.transport.invoke(payload, cancellation=token)
        except TimeoutError:
            return self._failure(
                request, "failed", "provider_timeout",
                provenance=attempt_provenance, health=health,
            )
        except Exception as exc:
            code = getattr(exc, "code", "")
            reason = {
                "provider_timeout": "provider_timeout", "timeout": "provider_timeout",
                "wall_timeout": "provider_timeout",
                "provider_unavailable": "provider_unavailable", "unavailable": "provider_unavailable",
                "sandbox_unavailable": "provider_unavailable", "provider_revoked": "provider_unavailable",
                "cancelled": "user_cancelled", "invalid_output": "invalid_output",
            }.get(code, "provider_error")
            status = "cancelled" if reason == "user_cancelled" else (
                "unavailable" if reason == "provider_unavailable" else "failed"
            )
            return self._failure(
                request, status, reason,
                provenance=attempt_provenance, health=health,
            )
        finally:
            with self._active_lock:
                self._active.pop(request.invocation_id, None)

        elapsed = time.monotonic() - started
        provenance = copy.deepcopy(attempt_provenance)
        try:
            provenance.update(self._execution_provenance(response, payload))
            usage = _normalize_usage(response.get("usage"))
        except ProviderValidationError:
            usage = _unknown_usage()
        if token.cancelled:
            return self._failure(
                request, "cancelled", token.reason, usage=usage,
                provenance=provenance, late_result_rejected=True, health=health,
            )
        if budget.timeout_s is not None and elapsed > budget.timeout_s:
            return self._failure(
                request, "failed", "provider_timeout", usage=usage,
                provenance=provenance, health=health,
            )

        try:
            output, coverage, usage, money = self._validate_response(request, response, actual)
            execution = self._execution_provenance(response, payload)
        except ProviderValidationError as exc:
            reason = "invalid_provenance" if exc.code == "invalid_provenance" else "invalid_output"
            return self._failure(
                request, "failed", reason, usage=usage,
                provenance=provenance, health=health,
            )
        for dimension, limit in budget.max_usage.items():
            value = usage[dimension]
            if value is not None and value > limit:
                return self._failure(
                    request, "failed", "budget_exceeded", usage=usage,
                    provenance=execution, health=health,
                )
        if response["validity"]["state"] == "invalid" or coverage["measurement_validity"] == "invalid":
            return self._failure(
                request, "failed", "measurement_invalid", usage=usage,
                provenance=execution, health=health,
            )

        provenance = self._base_provenance(
            request,
            real_calls=execution["real_call_count"],
            mock_calls=execution["mock_call_count"],
        )
        provenance.update(execution)
        provenance["health"] = copy.deepcopy(health)
        coverage["actual_input_manifest"] = actual.model_dump(mode="json")
        budget_left = {
            dimension: (
                budget.max_usage[dimension] - usage[dimension]
                if dimension in budget.max_usage and usage[dimension] is not None else None
            )
            for dimension in DIMENSIONS
        }
        merge_scope = {
            "evaluation": "evaluation_only",
            "production": "production",
            "certified": "certified",
        }[request.purpose]
        certified = self.manifest.status == "active" \
            and self.manifest.quality_gate.status == "passed" and self._is_real \
            and response["validity"]["state"] == "valid" \
            and coverage["measurement_validity"] == "valid"
        return ProviderResult(
            status="succeeded",
            reason_code=None,
            output=output,
            coverage=coverage,
            validity=copy.deepcopy(response["validity"]),
            usage=usage,
            money=money,
            budget_left=budget_left,
            provenance=provenance,
            execution_kind=execution["kind"],
            admission=self.manifest.status,
            merge_scope=merge_scope,
            certified_eligible=certified,
        )


class ProviderRegistry:
    """Single capability→manifest→runtime projection with explicit gaps."""

    def __init__(self) -> None:
        self._manifests: dict[str, ProviderManifest] = {}
        self._runtimes: dict[str, ProviderRuntime] = {}
        self._gaps: dict[str, CapabilityGap] = {}

    def register(self, manifest: ProviderManifest, runtime: ProviderRuntime | None = None) -> None:
        if not isinstance(manifest, ProviderManifest):
            raise TypeError("manifest must be ProviderManifest")
        if runtime is not None and runtime.manifest.to_dict() != manifest.to_dict():
            raise ValueError("runtime and manifest differ")
        capability_id = manifest.capability_id
        existing = self._manifests.get(capability_id)
        if existing is not None:
            if existing.to_dict() != manifest.to_dict():
                raise ValueError("capability_id already registered")
            current = self._runtimes.get(capability_id)
            if current is runtime:
                return
            if current is None and runtime is not None:
                self._runtimes[capability_id] = runtime
                return
            raise ValueError("capability_id already registered")
        self._manifests[capability_id] = manifest
        if runtime is not None:
            self._runtimes[capability_id] = runtime
        self._gaps.pop(capability_id, None)

    def register_gap(self, gap: CapabilityGap) -> None:
        self._gaps[gap.to_dict()["capability_id"]] = gap

    def manifests(self) -> list[ProviderManifest]:
        return [self._manifests[key] for key in sorted(self._manifests)]

    @staticmethod
    def _capability_id(capability: ProviderCapability | str) -> str:
        return capability.capability_id if isinstance(capability, ProviderCapability) else capability

    def resolve(self, capability_id: ProviderCapability | str, *, purpose: Purpose = "production") -> ProviderRuntime:
        if purpose not in {"production", "evaluation", "certified"}:
            raise ValueError("invalid resolution purpose")
        key = self._capability_id(capability_id)
        runtime = self._runtimes.get(key)
        if runtime is not None:
            allowed = (
                purpose == "evaluation" and runtime.manifest.status in {"evaluation_only", "active"}
                or purpose in {"production", "certified"} and runtime.manifest.status == "active"
            )
            if not allowed:
                capability = next((item for item in ProviderCapability if item.capability_id == key), None)
                if capability is not None:
                    raise CapabilityGapError(capability_gap(capability, code="provider_not_active"))
                raise ProviderAdmissionError("provider_not_admitted_for_purpose")
            return runtime
        gap = self._gaps.get(key)
        if gap is not None:
            raise CapabilityGapError(gap)
        capability = next((item for item in ProviderCapability if item.capability_id == key), None)
        if capability is not None:
            raise CapabilityGapError(capability_gap(capability))
        raise CapabilityGapError(CapabilityGap(
            capability=key,
            code="capability_not_found",
            required_provider_kind="unknown",
            required_claim_support={},
            message={"zh": "能力未注册。", "en": "The capability is not registered."},
            alternatives=({"zh": "注册真实 Provider。", "en": "Register a real provider."},),
        ))

    @staticmethod
    def _gap_projection(gap: CapabilityGap) -> dict[str, Any]:
        capability = gap.capability
        schemas = capability_schemas(capability) if isinstance(capability, ProviderCapability) else ({}, {})
        return {
            "capability": capability,
            "capability_id": gap.to_dict()["capability_id"],
            "provider_id": None,
            "availability": "capability_gap",
            "certified_eligible": False,
            "controlled_baseline_eligible": False,
            "input_schema": copy.deepcopy(schemas[0]),
            "output_schema": copy.deepcopy(schemas[1]),
            "tool_card": None,
            "gap": gap.to_dict(),
        }

    def projection(self, *, purpose: Purpose = "production") -> list[dict[str, Any]]:
        if purpose not in {"production", "evaluation", "certified"}:
            raise ValueError("invalid projection purpose")
        result: list[dict[str, Any]] = []
        admitted: set[str] = set()
        for capability_id, manifest in self._manifests.items():
            allowed = purpose == "evaluation" and manifest.status in {"evaluation_only", "active"} \
                or purpose == "production" and manifest.status == "active" \
                or purpose == "certified" and manifest.status == "active" \
                and manifest.quality_gate.status == "passed"
            if not allowed:
                continue
            item = manifest.projection()
            item["capability"] = next(
                (entry for entry in ProviderCapability if entry.capability_id == capability_id),
                capability_id,
            )
            item["runtime_available"] = capability_id in self._runtimes
            if not item["runtime_available"]:
                item["availability"] = "provider_unavailable"
            result.append(item)
            admitted.add(capability_id)
        for capability_id, gap in self._gaps.items():
            if capability_id not in admitted:
                result.append(self._gap_projection(gap))
        return sorted(result, key=lambda item: item["capability_id"])


__all__ = [
    "ABI_VERSION",
    "CapabilityGap",
    "CapabilityGapError",
    "CancellationToken",
    "ClaimSupportError",
    "ProviderAdmissionError",
    "ProviderRegistry",
    "ProviderRequest",
    "ProviderResult",
    "ProviderRuntime",
    "ProviderValidationError",
    "RequestBudget",
    "SidecarTransport",
    "capability_gap",
]
