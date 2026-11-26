"""Capability Provider manifest and typed capability contracts for 043.

A manifest is a declaration, not proof that an algorithm is deployed.  The four
built-in capability identifiers have deliberately narrow semantics: closed-set
labels, generic embeddings and a single contact observation cannot be registered
as referring/open-vocabulary, cross-frame association, continuous interaction or
visual-quality evidence.

The authoritative wire shape remains ``043/contracts/provider-manifest.schema.json``.
These models add executable cross-field gates without modifying that contract.
"""
from __future__ import annotations

import copy
from datetime import datetime
from enum import Enum
from typing import Any, Literal, Mapping

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
ProviderStatus = Literal["draft", "disabled", "evaluation_only", "active", "withdrawn"]
ClaimState = Literal["supported", "unsupported", "unknown"]
UsageDimension = Literal[
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes", "media_decode_s",
]


class ProviderCapability(str, Enum):
    """The four capability families required by FR-089/SC-025."""

    REFERRING_OPEN_VOCABULARY = "referring_open_vocabulary"
    CROSS_FRAME_ASSOCIATION = "cross_frame_association"
    INTERACTION_MEASUREMENT = "interaction_measurement"
    VISUAL_QUALITY = "visual_quality"

    @property
    def capability_id(self) -> str:
        return _CAPABILITY_IDS[self]

    @property
    def provider_kind(self) -> str:
        return _CAPABILITY_KINDS[self]


_CAPABILITY_IDS = {
    ProviderCapability.REFERRING_OPEN_VOCABULARY: "video.objects.locate",
    ProviderCapability.CROSS_FRAME_ASSOCIATION: "video.objects.associate",
    ProviderCapability.INTERACTION_MEASUREMENT: "video.interaction.measure",
    ProviderCapability.VISUAL_QUALITY: "video.visual.quality",
}
_CAPABILITY_KINDS = {
    ProviderCapability.REFERRING_OPEN_VOCABULARY: "referring_expression",
    ProviderCapability.CROSS_FRAME_ASSOCIATION: "tracking",
    ProviderCapability.INTERACTION_MEASUREMENT: "interaction_measurement",
    ProviderCapability.VISUAL_QUALITY: "visual_quality",
}
_TOOL_NAMES = {
    ProviderCapability.REFERRING_OPEN_VOCABULARY: "locate_referred_objects",
    ProviderCapability.CROSS_FRAME_ASSOCIATION: "associate_cross_frame_objects",
    ProviderCapability.INTERACTION_MEASUREMENT: "measure_object_pair_interaction",
    ProviderCapability.VISUAL_QUALITY: "assess_visual_quality",
}
_ID_TO_CAPABILITY = {item.capability_id: item for item in ProviderCapability}


class ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, str_strip_whitespace=True,
    )


class LocalizedText(ContractModel):
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class CapabilityDescription(ContractModel):
    kind: Literal[
        "detection", "segmentation", "tracking", "measurement", "referring_expression",
        "interaction_measurement", "visual_quality", "reid", "asr", "ocr", "model",
        "media", "retrieval", "other",
    ]
    layer: Literal["free_signal", "measurement", "semantics", "platform"]
    name: LocalizedText
    description: LocalizedText
    not_capable: LocalizedText


class ClaimSupport(ContractModel):
    presence_only: ClaimState = "unsupported"
    contact_or_relation: ClaimState = "unsupported"
    measurement_only: ClaimState = "unsupported"
    continuous_process: ClaimState = "unsupported"
    outcome_observation: ClaimState = "unsupported"
    outcome_achievement: ClaimState = "unsupported"


class Implementation(ContractModel):
    kind: Literal["builtin", "signed_sidecar", "sandbox_subprocess"]
    artifact_ref: str = Field(min_length=1)
    digest: str = Field(min_length=8)
    entrypoint: str = Field(min_length=1)
    runtime: str = Field(min_length=1)
    declarative_only: Literal[False] = False


class ArgumentPolicy(ContractModel):
    empty_object_rule: Literal["allowed_only_when_input_schema_has_no_required_inputs"]
    typed_schema_is_authoritative: Literal[True]
    secrets_forbidden: Literal[True]


class ToolCost(ContractModel):
    tokens: float | None = Field(default=None, strict=True, ge=0)
    wall_s: float | None = Field(default=None, strict=True, ge=0)
    frames: int | None = Field(default=None, strict=True, ge=0)
    small_model: bool


class ToolFailure(ContractModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    fallback: LocalizedText


class ToolCardModel(ContractModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    layer: Literal["free_signal", "measurement", "semantics", "platform"]
    input_schema_ref: Literal["#/input_schema"]
    output_schema_ref: Literal["#/output_schema"]
    cost: ToolCost
    permission: Literal["read", "spend", "write"]
    coverage: dict[str, Any]
    failure: ToolFailure
    evidence: dict[str, Any]
    not_capable: LocalizedText
    i18n: LocalizedText


class CostModel(ContractModel):
    estimate_method: str = Field(min_length=1)
    usage_dimensions: list[UsageDimension] = Field(min_length=1)
    unknown_policy: Literal["null_not_zero"]
    direct_and_indirect_model_calls_required: Literal[True]
    local_compute_required: Literal[True]

    @model_validator(mode="after")
    def unique_dimensions(self) -> CostModel:
        if len(set(self.usage_dimensions)) != len(self.usage_dimensions):
            raise ValueError("usage dimensions must be unique")
        return self


class CoverageSemantics(ContractModel):
    partition: Literal["inspected", "measured", "sampled", "indexed", "none"]
    failure_partition: Literal["failed"]
    modalities: list[Literal["visual", "audio", "ocr", "asr", "metadata"]] = Field(min_length=1)
    roi_policy: Literal["required", "optional", "not_applicable"]
    actual_timestamps_required: Literal[True]
    max_gap_required: Literal[True]
    question_scoped_required: Literal[True]
    semantic_status_required: Literal[True]
    measurement_validity_required: Literal[True]
    source_frame_refs_required: bool | None = None
    seek_measurement_required: bool | None = None
    actual_model_input_manifest_required: bool | None = None

    @model_validator(mode="after")
    def unique_modalities(self) -> CoverageSemantics:
        if len(set(self.modalities)) != len(self.modalities):
            raise ValueError("coverage modalities must be unique")
        return self


class ValiditySemantics(ContractModel):
    measurement_validity_values: list[Literal["valid", "invalid", "not_applicable", "unknown"]] = Field(min_length=1)
    invalid_reason_codes: list[str]
    control_policy_ref: str | None
    not_applicable_reason_required: Literal[True]


class CancellationSemantics(ContractModel):
    supported: bool
    grace_s: float = Field(ge=0)
    late_result_policy: Literal["record_rejected_without_state_merge"]


class HealthSemantics(ContractModel):
    check_method: str = Field(min_length=1)
    interval_s: float = Field(gt=0)
    timeout_s: float = Field(gt=0)
    status: Literal["unknown", "ready", "degraded", "unavailable"]
    last_checked_at: datetime | None
    reason_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")


class InvocationSemantics(ContractModel):
    timeout_s: float = Field(gt=0)
    idempotency_required: Literal[True]
    cancellation: CancellationSemantics
    health: HealthSemantics


class ReviewedLicense(ContractModel):
    spdx_id: str = Field(min_length=1)
    status: Literal["pending", "approved", "rejected"]
    review_ref: str = Field(min_length=1)


class SignatureReview(ContractModel):
    algorithm: str = Field(min_length=1)
    signed_digest: str = Field(min_length=8)
    status: Literal["pending", "verified", "failed"]
    review_ref: str = Field(min_length=1)


class ResourceLimits(ContractModel):
    cpu_s: float | None = Field(default=None, gt=0)
    wall_s: float | None = Field(default=None, gt=0)
    memory_bytes: int | None = Field(default=None, gt=0)
    storage_bytes: int | None = Field(default=None, gt=0)


class SandboxDeclaration(ContractModel):
    profile: str = Field(min_length=1)
    filesystem_policy: Literal["read_refs_only", "scratch_only", "none"]
    network_policy: Literal["disabled", "restricted_allowlist"]
    resource_limits: ResourceLimits


class SecurityDeclaration(ContractModel):
    license: ReviewedLicense
    signature: SignatureReview
    sandbox: SandboxDeclaration
    permissions: list[Literal["read_media", "read_index", "spend_model", "write_artifact", "external_side_effect"]]
    credentials_policy: Literal["runtime_injection_only_no_manifest_credentials"]
    supply_chain_review_ref: str = Field(min_length=1)
    withdrawal_review_ref: str = Field(min_length=1)


class QualityGate(ContractModel):
    status: Literal["pending", "passed", "failed"]
    independent_dataset_ref: str | None
    baseline_refs: list[str]
    human_review_ref: str | None
    bilingual_review_ref: str | None
    rollback_plan_ref: str = Field(min_length=1)
    evidence_refs: list[str]


class IsolationDeclaration(ContractModel):
    configuration_scope: Literal["tenant"]
    content_scope: Literal["tenant_user"]
    unauthorized_and_missing_share_404: Literal[True]


class RegistrationDeclaration(ContractModel):
    extension_registration_ref: str = Field(min_length=1)
    pack_installation_ref: str | None
    capability_catalog_ref: str = Field(min_length=1)


class ProviderDependency(ContractModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    license_spdx: str = Field(min_length=1)
    artifact_ref: str = Field(min_length=1)
    digest: str = Field(min_length=8)


class ClaimSupportError(ValueError):
    """A claim exceeds its declaration or lacks the required independent facets."""

    def __init__(self, claim: str, reason: str):
        self.claim = claim
        self.code = "claim_support_missing"
        super().__init__(f"{claim}: {reason}")


class ProviderManifest(ContractModel):
    schema_version: Literal["1.0.0", "1.1.0"]
    provider_id: str = Field(pattern=r"^prv_[A-Za-z0-9_-]+$")
    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,127}$")
    version: str = Field(min_length=1)
    status: ProviderStatus
    capability: CapabilityDescription
    claim_support: ClaimSupport | None = None
    implementation: Implementation
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    argument_policy: ArgumentPolicy
    card: ToolCardModel = Field(alias="tool_card")
    cost_model: CostModel
    coverage_semantics: CoverageSemantics
    validity_semantics: ValiditySemantics
    invocation: InvocationSemantics
    security: SecurityDeclaration
    quality_gate: QualityGate
    isolation: IsolationDeclaration
    registration: RegistrationDeclaration
    dependencies: list[ProviderDependency]
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_manifest(self) -> ProviderManifest:
        for label, schema in (("input", self.input_schema), ("output", self.output_schema)):
            if schema.get("$schema") != SCHEMA_DIALECT or "type" not in schema:
                raise ValueError(f"{label} schema must be a typed JSON Schema 2020-12 object")
            Draft202012Validator.check_schema(schema)
        if self.card.layer != self.capability.layer:
            raise ValueError("tool card and capability layers differ")
        if "external_side_effect" in self.security.permissions and self.card.permission != "write":
            raise ValueError("external side effects require write permission")

        required = _ID_TO_CAPABILITY.get(self.capability_id)
        if required is not None:
            if self.capability.kind != required.provider_kind:
                raise ValueError(
                    f"capability {required.value} requires kind={required.provider_kind}; "
                    "closed-set labels, generic embeddings or generic measurements are insufficient",
                )
            self._validate_builtin_claim_support(required)

        if self.schema_version == "1.0.0":
            if self.claim_support is not None:
                raise ValueError("legacy 1.0.0 manifest cannot declare 1.1 claim_support")
            if self.status in {"evaluation_only", "active"}:
                raise ValueError("evaluation_only/active status requires schema 1.1.0")
        else:
            if self.claim_support is None:
                raise ValueError("schema 1.1.0 requires claim_support")
            coverage = self.coverage_semantics
            if coverage.source_frame_refs_required is None \
                    or coverage.seek_measurement_required is None \
                    or coverage.actual_model_input_manifest_required is None:
                raise ValueError("1.1 coverage requires source frame, seek and actual-input declarations")

        if "visual" in self.coverage_semantics.modalities:
            if self.coverage_semantics.source_frame_refs_required is not True:
                raise ValueError("visual providers require source_frame_refs_required=true")
            if self.coverage_semantics.actual_model_input_manifest_required is not True:
                raise ValueError("visual providers require actual_model_input_manifest_required=true")

        if self.status == "evaluation_only":
            if self.schema_version != "1.1.0" or self.quality_gate.status != "pending":
                raise ValueError("evaluation_only requires 1.1.0 and quality_gate=pending")
            self._require_security_gate()
        if self.status == "active":
            if self.schema_version != "1.1.0":
                raise ValueError("active status requires schema 1.1.0")
            self._require_security_gate()
            quality = self.quality_gate
            if quality.status != "passed" or not quality.independent_dataset_ref \
                    or not quality.baseline_refs or not quality.human_review_ref \
                    or not quality.bilingual_review_ref or not quality.evidence_refs:
                raise ValueError("active quality gate requires independent data, baselines, human/bilingual review and evidence")
        return self

    def _require_security_gate(self) -> None:
        if self.security.license.status != "approved" or self.security.signature.status != "verified":
            raise ValueError("evaluation_only/active requires approved license and verified signature")

    def _validate_builtin_claim_support(self, capability: ProviderCapability) -> None:
        if self.claim_support is None:
            return
        allowed = {
            ProviderCapability.REFERRING_OPEN_VOCABULARY: {"presence_only"},
            ProviderCapability.CROSS_FRAME_ASSOCIATION: {"presence_only"},
            ProviderCapability.VISUAL_QUALITY: {"measurement_only"},
            ProviderCapability.INTERACTION_MEASUREMENT: {
                "presence_only", "contact_or_relation", "measurement_only",
                "continuous_process", "outcome_observation", "outcome_achievement",
            },
        }[capability]
        for field_name in ClaimSupport.model_fields:
            if field_name not in allowed and getattr(self.claim_support, field_name) == "supported":
                raise ValueError(f"{capability.value} cannot claim {field_name}")
        if self.claim_support.continuous_process == "supported" \
                and self.claim_support.measurement_only != "supported":
            raise ValueError("continuous process requires explicit measurement support")

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> ProviderManifest:
        return cls.model_validate(dict(payload))

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=False)

    def tool_card(self) -> dict[str, Any]:
        """Return the executable tool-card projection, including actual schemas."""

        card = self.card.model_dump(mode="json", exclude_none=False)
        card.update({
            "capability_id": self.capability_id,
            "provider_id": self.provider_id,
            "provider_version": self.version,
            "status": self.status,
            "availability": self._availability(),
            "input_schema": copy.deepcopy(self.input_schema),
            "output_schema": copy.deepcopy(self.output_schema),
            "claim_support": (
                self.claim_support.model_dump(mode="json") if self.claim_support is not None else None
            ),
            "certified_eligible": self.status == "active" and self.quality_gate.status == "passed",
            "controlled_baseline_eligible": False,
        })
        return card

    def tool_descriptor(self) -> dict[str, Any]:
        """Fields consumed by session ``ToolDescriptor``; handler is supplied by the adapter."""

        return {
            "capability_id": self.capability_id,
            "capability_version": self.version,
            "provider_id": self.provider_id,
            "provider_version": self.version,
            "input_schema": copy.deepcopy(self.input_schema),
            "output_schema": copy.deepcopy(self.output_schema),
            "permission": self.card.permission,
        }

    def _availability(self) -> str:
        return (
            "available" if self.status == "active" and self.invocation.health.status != "unavailable"
            else self.status
        )

    def projection(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "provider_id": self.provider_id,
            "version": self.version,
            "status": self.status,
            "availability": self._availability(),
            "certified_eligible": self.status == "active" and self.quality_gate.status == "passed",
            "controlled_baseline_eligible": False,
            "tool_card": self.tool_card(),
            "manifest": self.to_dict(),
        }


def _frame_array() -> dict[str, Any]:
    return {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}}


def _target_pair_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["left_track_id", "right_track_id"],
        "properties": {
            "left_track_id": {"type": "string", "minLength": 1},
            "right_track_id": {"type": "string", "minLength": 1},
        },
    }


def _input_schema(capability: ProviderCapability) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "actual_input_manifest": {"type": "object", "minProperties": 1},
        "roi": {"type": ["object", "null"]},
    }
    required = ["actual_input_manifest"]
    if capability == ProviderCapability.REFERRING_OPEN_VOCABULARY:
        properties["query"] = {"type": "string", "minLength": 1}
        required.append("query")
    elif capability == ProviderCapability.CROSS_FRAME_ASSOCIATION:
        properties["tracklets"] = {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["tracklet_id", "source_frame_refs"],
                "properties": {
                    "tracklet_id": {"type": "string", "minLength": 1},
                    "source_frame_refs": _frame_array(),
                },
            },
        }
        required.append("tracklets")
    elif capability == ProviderCapability.INTERACTION_MEASUREMENT:
        properties["target_pair"] = _target_pair_schema()
        properties["measurement"] = {"type": "string", "minLength": 1}
        required.extend(["target_pair", "measurement"])
    return {
        "$schema": SCHEMA_DIALECT,
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }


def _output_schema(capability: ProviderCapability) -> dict[str, Any]:
    common = {"synthetic": {"type": "boolean"}, "claim_evidence": {"type": "object"}}
    if capability == ProviderCapability.REFERRING_OPEN_VOCABULARY:
        specific = {
            "instances": {
                "type": "array",
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["entity_id", "query", "source_frame_refs", "localization"],
                    "properties": {
                        "entity_id": {"type": "string", "minLength": 1},
                        "query": {"type": "string", "minLength": 1},
                        "source_frame_refs": _frame_array(),
                        "localization": {"type": "object"},
                    },
                },
            },
        }
    elif capability == ProviderCapability.CROSS_FRAME_ASSOCIATION:
        specific = {
            "tracklets": {
                "type": "array",
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": [
                        "association_id", "source_tracklet_ids", "source_frame_refs",
                        "association_kind", "real_world_identity",
                    ],
                    "properties": {
                        "association_id": {"type": "string", "minLength": 1},
                        "source_tracklet_ids": _frame_array(),
                        "source_frame_refs": _frame_array(),
                        "association_kind": {"enum": ["candidate", "measured_association"]},
                        "real_world_identity": {"type": "null"},
                    },
                },
            },
        }
    elif capability == ProviderCapability.INTERACTION_MEASUREMENT:
        specific = {
            "measurements": {
                "type": "array",
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["target_pair", "samples", "validity"],
                    "properties": {
                        "target_pair": _target_pair_schema(),
                        "samples": {
                            "type": "array",
                            "items": {
                                "type": "object", "additionalProperties": False,
                                "required": ["source_frame_ref", "t", "value", "unit", "validity"],
                                "properties": {
                                    "source_frame_ref": {"type": "string", "minLength": 1},
                                    "t": {"type": "number", "minimum": 0},
                                    "value": {"type": ["number", "null"]},
                                    "unit": {"type": "string", "minLength": 1},
                                    "validity": {"enum": ["valid", "invalid", "unknown"]},
                                },
                            },
                        },
                        "validity": {"enum": ["valid", "invalid", "unknown"]},
                    },
                },
            },
        }
    else:
        specific = {
            "quality": {
                "type": "array",
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["source_frame_ref", "visibility", "occlusion_ratio", "blur_score", "validity"],
                    "properties": {
                        "source_frame_ref": {"type": "string", "minLength": 1},
                        "visibility": {"enum": ["visible", "occluded", "outside_clip", "unknown"]},
                        "occlusion_ratio": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
                        "blur_score": {"type": ["number", "null"], "minimum": 0},
                        "validity": {"enum": ["valid", "invalid", "unknown"]},
                    },
                },
            },
        }
    field_name = next(iter(specific))
    return {
        "$schema": SCHEMA_DIALECT,
        "type": "object",
        "additionalProperties": False,
        "required": ["synthetic", field_name, "claim_evidence"],
        "properties": {**common, **specific},
    }


def capability_schemas(capability: ProviderCapability | str) -> tuple[dict[str, Any], dict[str, Any]]:
    item = ProviderCapability(capability)
    return _input_schema(item), _output_schema(item)


def _default_claim_support(capability: ProviderCapability) -> dict[str, str]:
    values = {name: "unsupported" for name in ClaimSupport.model_fields}
    if capability in {ProviderCapability.REFERRING_OPEN_VOCABULARY, ProviderCapability.CROSS_FRAME_ASSOCIATION}:
        values["presence_only"] = "supported"
    elif capability == ProviderCapability.VISUAL_QUALITY:
        values["measurement_only"] = "supported"
    else:
        values.update({
            "presence_only": "supported",
            "contact_or_relation": "supported",
            "measurement_only": "supported",
            "continuous_process": "supported",
            "outcome_observation": "unknown",
        })
    return values


def required_claim_support(capability: ProviderCapability | str) -> dict[str, str]:
    """Minimum claim facets a real deployment may declare for a built-in capability."""

    return copy.deepcopy(_default_claim_support(ProviderCapability(capability)))


def make_sidecar_manifest(
    capability: ProviderCapability | str,
    *,
    provider_id: str,
    version: str,
    artifact_ref: str,
    digest: str,
    status: ProviderStatus = "draft",
    input_schema: Mapping[str, Any] | None = None,
    output_schema: Mapping[str, Any] | None = None,
    claim_support: Mapping[str, str] | None = None,
    quality_gate: Mapping[str, Any] | None = None,
    security: Mapping[str, Any] | None = None,
    health_status: Literal["unknown", "ready", "degraded", "unavailable"] = "unknown",
    created_at: str = "2026-11-16T04:00:00Z",
    updated_at: str | None = None,
) -> ProviderManifest:
    """Build a deployable sidecar declaration; it performs no security verification itself."""

    item = ProviderCapability(capability)
    default_input, default_output = capability_schemas(item)
    gate_passed = status == "active"
    quality = {
        "status": "passed" if gate_passed else "pending",
        "independent_dataset_ref": None,
        "baseline_refs": [],
        "human_review_ref": None,
        "bilingual_review_ref": None,
        "rollback_plan_ref": f"reviews/{provider_id}/rollback",
        "evidence_refs": [],
    }
    if quality_gate is not None:
        quality.update(dict(quality_gate))
    admitted = status in {"evaluation_only", "active"}
    security_value = {
        "license": {
            "spdx_id": "Apache-2.0", "status": "approved" if admitted else "pending",
            "review_ref": f"reviews/{provider_id}/license",
        },
        "signature": {
            "algorithm": "sha256", "signed_digest": digest,
            "status": "verified" if admitted else "pending",
            "review_ref": f"reviews/{provider_id}/signature",
        },
        "sandbox": {
            "profile": "provider-sidecar-minimal",
            "filesystem_policy": "read_refs_only",
            "network_policy": "disabled",
            "resource_limits": {
                "cpu_s": 60.0, "wall_s": 30.0,
                "memory_bytes": 1_073_741_824, "storage_bytes": 10_485_760,
            },
        },
        "permissions": ["read_media"],
        "credentials_policy": "runtime_injection_only_no_manifest_credentials",
        "supply_chain_review_ref": f"reviews/{provider_id}/supply-chain",
        "withdrawal_review_ref": f"reviews/{provider_id}/withdrawal",
    }
    if security is not None:
        security_value.update(dict(security))
    name = _TOOL_NAMES[item]
    not_capable = {
        ProviderCapability.REFERRING_OPEN_VOCABULARY: (
            "闭集类别或通用嵌入不等于开放词汇定位；不证明持续过程或结果。",
            "Closed-set labels or generic embeddings are not open-vocabulary grounding; no process or outcome proof.",
        ),
        ProviderCapability.CROSS_FRAME_ASSOCIATION: (
            "仅提供匿名跨帧关联候选，不确认真实身份或交互结果。",
            "Provides anonymous cross-frame association candidates only; no real-world identity or interaction outcome.",
        ),
        ProviderCapability.INTERACTION_MEASUREMENT: (
            "静态接触不等于持续过程，测量不自动证明结果达成。",
            "Static contact is not a continuous process and a measurement does not prove outcome achievement.",
        ),
        ProviderCapability.VISUAL_QUALITY: (
            "只报告遮挡、离画与可读性质量，不判断对象或事件是否存在。",
            "Reports occlusion, clipping and readability only; does not decide object or event existence.",
        ),
    }[item]
    bilingual = LocalizedText(zh=not_capable[0], en=not_capable[1])
    payload = {
        "schema_version": "1.1.0",
        "provider_id": provider_id,
        "capability_id": item.capability_id,
        "version": version,
        "status": status,
        "capability": {
            "kind": item.provider_kind,
            "layer": "measurement",
            "name": {"zh": name.replace("_", " "), "en": name.replace("_", " ")},
            "description": bilingual.model_dump(),
            "not_capable": bilingual.model_dump(),
        },
        "claim_support": dict(claim_support if claim_support is not None else _default_claim_support(item)),
        "implementation": {
            "kind": "signed_sidecar", "artifact_ref": artifact_ref, "digest": digest,
            "entrypoint": "provider.v1.invoke", "runtime": "panoptes-provider-json-abi@1",
            "declarative_only": False,
        },
        "input_schema": copy.deepcopy(dict(input_schema) if input_schema is not None else default_input),
        "output_schema": copy.deepcopy(dict(output_schema) if output_schema is not None else default_output),
        "argument_policy": {
            "empty_object_rule": "allowed_only_when_input_schema_has_no_required_inputs",
            "typed_schema_is_authoritative": True,
            "secrets_forbidden": True,
        },
        "tool_card": {
            "name": name,
            "layer": "measurement",
            "input_schema_ref": "#/input_schema",
            "output_schema_ref": "#/output_schema",
            "cost": {"tokens": 0, "wall_s": None, "frames": None, "small_model": True},
            "permission": "read",
            "coverage": {
                "lane": "measured" if item != ProviderCapability.REFERRING_OPEN_VOCABULARY else "inspected",
                "density_fps": None,
            },
            "failure": {
                "code": "provider_unavailable",
                "fallback": {"zh": "Provider 不可用，不能据此作内容否定。", "en": "Provider unavailable; no content negative can be inferred."},
            },
            "evidence": {
                "shape": (
                    "instances" if item == ProviderCapability.REFERRING_OPEN_VOCABULARY
                    else "timeline" if item == ProviderCapability.CROSS_FRAME_ASSOCIATION
                    else "measurement"
                ),
            },
            "not_capable": bilingual.model_dump(),
            "i18n": bilingual.model_dump(),
        },
        "cost_model": {
            "estimate_method": "sidecar_reported_actual_usage",
            "usage_dimensions": [
                "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
                "decoded_frames", "storage_bytes", "media_decode_s",
            ],
            "unknown_policy": "null_not_zero",
            "direct_and_indirect_model_calls_required": True,
            "local_compute_required": True,
        },
        "coverage_semantics": {
            "partition": "measured" if item != ProviderCapability.REFERRING_OPEN_VOCABULARY else "inspected",
            "failure_partition": "failed",
            "modalities": ["visual"],
            "roi_policy": "required" if item == ProviderCapability.INTERACTION_MEASUREMENT else "optional",
            "actual_timestamps_required": True,
            "max_gap_required": True,
            "question_scoped_required": True,
            "semantic_status_required": True,
            "measurement_validity_required": True,
            "source_frame_refs_required": True,
            "seek_measurement_required": True,
            "actual_model_input_manifest_required": True,
        },
        "validity_semantics": {
            "measurement_validity_values": ["valid", "invalid", "not_applicable", "unknown"],
            "invalid_reason_codes": ["provider_unavailable", "target_missing", "measurement_invalid", "visual_quality_unknown"],
            "control_policy_ref": None,
            "not_applicable_reason_required": True,
        },
        "invocation": {
            "timeout_s": 30.0,
            "idempotency_required": True,
            "cancellation": {
                "supported": True, "grace_s": 1.0,
                "late_result_policy": "record_rejected_without_state_merge",
            },
            "health": {
                "check_method": "sidecar.health", "interval_s": 60.0, "timeout_s": 2.0,
                "status": health_status, "last_checked_at": None,
                "reason_code": "not_checked" if health_status == "unknown" else None,
            },
        },
        "security": security_value,
        "quality_gate": quality,
        "isolation": {
            "configuration_scope": "tenant", "content_scope": "tenant_user",
            "unauthorized_and_missing_share_404": True,
        },
        "registration": {
            "extension_registration_ref": f"extensions/{provider_id}",
            "pack_installation_ref": None,
            "capability_catalog_ref": item.capability_id,
        },
        "dependencies": [],
        "created_at": created_at,
        "updated_at": updated_at or created_at,
    }
    return ProviderManifest.model_validate(payload)


def validate_claim_evidence(
    manifest: ProviderManifest,
    claim: str,
    evidence: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Fail closed when a declaration or its evidence cannot support a claim.

    In particular, one static contact measurement can never be upgraded to a
    continuous process.  Outcome achievement needs its own explicit declaration
    and outcome evidence, not a successful action attempt or contact sample.
    """

    if claim not in ClaimSupport.model_fields:
        raise ClaimSupportError(str(claim), "unknown claim facet")
    support = manifest.claim_support
    if support is None or getattr(support, claim) != "supported":
        raise ClaimSupportError(claim, "provider declaration does not support this claim")
    if not isinstance(evidence, Mapping):
        raise ClaimSupportError(claim, "typed evidence is required")

    if claim == "continuous_process":
        timestamps = evidence.get("timestamps")
        frames = evidence.get("source_frame_refs")
        measurements = evidence.get("measurement_refs")
        pair = evidence.get("target_pair")
        quality = evidence.get("quality_evidence_refs")
        interval = evidence.get("process_interval")
        coverage = evidence.get("coverage_refs")
        valid = (
            isinstance(timestamps, (list, tuple)) and len(set(timestamps)) >= 3
            and isinstance(frames, (list, tuple)) and len(frames) == len(timestamps)
            and isinstance(measurements, (list, tuple)) and len(measurements) >= 3
            and isinstance(pair, Mapping)
            and bool(pair.get("left_track_id")) and bool(pair.get("right_track_id"))
            and pair.get("left_track_id") != pair.get("right_track_id")
            and isinstance(quality, (list, tuple)) and bool(quality)
            and isinstance(interval, Mapping)
            and interval.get("t_start") == min(timestamps)
            and interval.get("t_end") == max(timestamps)
            and interval.get("t_end") > interval.get("t_start")
            and bool(interval.get("timebase_id"))
            and isinstance(coverage, (list, tuple)) and bool(coverage)
        )
        if not valid:
            raise ClaimSupportError(
                claim,
                "requires repeated pair-consistent measurements, actual frames and independent visual-quality evidence",
            )
    elif claim in {"contact_or_relation", "measurement_only"}:
        if not evidence.get("measurement_refs"):
            raise ClaimSupportError(claim, "measurement references are required")
    elif claim == "presence_only":
        if not evidence.get("source_frame_refs"):
            raise ClaimSupportError(claim, "actual source frames are required")
    elif claim == "outcome_observation":
        if not evidence.get("outcome_observation_refs"):
            raise ClaimSupportError(claim, "direct outcome observations are required")
    elif claim == "outcome_achievement":
        if evidence.get("outcome_status") != "achieved" or not evidence.get("outcome_evidence_refs"):
            raise ClaimSupportError(claim, "explicit achieved outcome evidence is required")
    return evidence


__all__ = [
    "ClaimSupport",
    "ClaimSupportError",
    "ProviderCapability",
    "ProviderManifest",
    "capability_schemas",
    "make_sidecar_manifest",
    "required_claim_support",
    "validate_claim_evidence",
]
