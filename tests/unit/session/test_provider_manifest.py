"""043 T140: provider manifest, typed schemas and admission projections."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from panoptes.providers.manifest import (
    ProviderCapability,
    ProviderManifest,
    make_sidecar_manifest,
    validate_claim_evidence,
)
from panoptes.providers.base import ClaimSupportError

ROOT = Path(__file__).resolve().parents[3]
MANIFEST_SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/provider-manifest.schema.json")
    .read_text(encoding="utf-8"),
)
DIGEST = "sha256:" + "a" * 64


def manifest(
    capability: ProviderCapability = ProviderCapability.INTERACTION_MEASUREMENT,
    *,
    status: str = "evaluation_only",
    quality_gate: dict | None = None,
) -> ProviderManifest:
    return make_sidecar_manifest(
        capability,
        provider_id=f"prv_{capability.value}",
        version="1.2.3",
        artifact_ref=f"sidecars/{capability.value}",
        digest=DIGEST,
        status=status,
        quality_gate=quality_gate,
    )


def active_quality() -> dict:
    return {
        "status": "passed",
        "independent_dataset_ref": "eval/independent-positive-negative@1",
        "baseline_refs": ["baseline/static-contact@1"],
        "human_review_ref": "review/provider-pair@1",
        "bilingual_review_ref": "review/provider-pair-bilingual@1",
        "rollback_plan_ref": "rollback/provider-pair@1",
        "evidence_refs": ["evidence/positive@1", "evidence/negative@1"],
    }


def assert_authoritative(value: ProviderManifest) -> None:
    errors = list(
        Draft202012Validator(MANIFEST_SCHEMA, format_checker=FormatChecker()).iter_errors(value.to_dict()),
    )
    assert not errors, "; ".join(error.message for error in errors)


@pytest.mark.parametrize("capability", list(ProviderCapability))
def test_sidecar_manifest_is_valid_against_043_schema(capability: ProviderCapability) -> None:
    value = manifest(capability)
    assert_authoritative(value)
    assert value.schema_version == "1.1.0"
    assert value.input_schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert value.output_schema["type"] == "object"
    assert value.argument_policy.typed_schema_is_authoritative is True
    assert value.coverage_semantics.source_frame_refs_required is True
    assert value.coverage_semantics.actual_model_input_manifest_required is True


def test_tool_card_and_interface_projection_share_one_capability_identity() -> None:
    value = manifest()
    card = value.tool_card()
    descriptor = value.tool_descriptor()
    projection = value.projection()

    assert card["capability_id"] == value.capability_id == "video.interaction.measure"
    assert card["provider_id"] == value.provider_id
    assert card["input_schema"] == value.input_schema
    assert card["output_schema"] == value.output_schema
    assert card["claim_support"]["continuous_process"] == "supported"
    assert descriptor == {
        "capability_id": value.capability_id,
        "capability_version": value.version,
        "provider_id": value.provider_id,
        "provider_version": value.version,
        "input_schema": value.input_schema,
        "output_schema": value.output_schema,
        "permission": "read",
    }
    assert projection["manifest"] == value.to_dict()
    assert projection["tool_card"] == card
    assert projection["availability"] == "evaluation_only"
    assert projection["certified_eligible"] is False
    assert projection["controlled_baseline_eligible"] is False


def test_active_requires_real_independent_quality_evidence() -> None:
    value = manifest(status="active", quality_gate=active_quality())
    assert_authoritative(value)
    assert value.projection()["certified_eligible"] is True

    payload = value.to_dict()
    payload["quality_gate"]["human_review_ref"] = None
    with pytest.raises(ValidationError, match="human_review|quality"):
        ProviderManifest.model_validate(payload)


def test_evaluation_only_cannot_be_promoted_by_changing_a_label() -> None:
    payload = manifest().to_dict()
    payload["status"] = "active"
    with pytest.raises(ValidationError, match="active|quality"):
        ProviderManifest.model_validate(payload)

    payload = manifest(status="active", quality_gate=active_quality()).to_dict()
    payload["status"] = "evaluation_only"
    with pytest.raises(ValidationError, match="evaluation_only|pending"):
        ProviderManifest.model_validate(payload)


def test_manifest_type_mismatch_and_unknown_fields_are_rejected() -> None:
    payload = manifest().to_dict()
    payload["tool_card"]["cost"]["tokens"] = "0"
    with pytest.raises(ValidationError):
        ProviderManifest.model_validate(payload)

    payload = manifest().to_dict()
    payload["quality_accuracy"] = 1.0
    with pytest.raises(ValidationError, match="quality_accuracy"):
        ProviderManifest.model_validate(payload)


def test_legacy_manifest_cannot_use_evaluation_only_or_active() -> None:
    payload = manifest(status="draft").to_dict()
    payload["schema_version"] = "1.0.0"
    del payload["claim_support"]
    legacy = ProviderManifest.model_validate(payload)
    assert legacy.claim_support is None

    for status in ("evaluation_only", "active"):
        invalid = copy.deepcopy(payload)
        invalid["status"] = status
        with pytest.raises(ValidationError, match="1.1.0|status"):
            ProviderManifest.model_validate(invalid)


@pytest.mark.parametrize(
    ("capability", "impostor_kind"),
    [
        (ProviderCapability.REFERRING_OPEN_VOCABULARY, "detection"),
        (ProviderCapability.CROSS_FRAME_ASSOCIATION, "reid"),
        (ProviderCapability.INTERACTION_MEASUREMENT, "measurement"),
        (ProviderCapability.VISUAL_QUALITY, "model"),
    ],
)
def test_closed_set_embedding_or_generic_model_cannot_impersonate_required_capability(
    capability: ProviderCapability,
    impostor_kind: str,
) -> None:
    payload = manifest(capability).to_dict()
    payload["capability"]["kind"] = impostor_kind
    with pytest.raises(ValidationError, match="kind|capability"):
        ProviderManifest.model_validate(payload)


def test_static_contact_is_not_continuous_process_or_outcome() -> None:
    value = manifest()
    static_contact = {
        "timestamps": [1.0],
        "source_frame_refs": ["frame_1"],
        "target_pair": {"left_track_id": "track_a", "right_track_id": "track_b"},
        "measurement_refs": ["measurement_contact"],
        "quality_evidence_refs": ["quality_1"],
    }
    with pytest.raises(ClaimSupportError, match="continuous_process"):
        validate_claim_evidence(value, "continuous_process", static_contact)
    with pytest.raises(ClaimSupportError, match="outcome_achievement"):
        validate_claim_evidence(value, "outcome_achievement", static_contact)

    process = {
        **static_contact,
        "timestamps": [0.9, 1.0, 1.1],
        "source_frame_refs": ["frame_0", "frame_1", "frame_2"],
        "measurement_refs": ["measurement_0", "measurement_1", "measurement_2"],
        "process_interval": {"t_start": 0.9, "t_end": 1.1, "timebase_id": "tb_real"},
        "coverage_refs": ["coverage_process"],
    }
    assert validate_claim_evidence(value, "continuous_process", process) == process
    two_static_samples = {
        **process,
        "timestamps": process["timestamps"][:2],
        "source_frame_refs": process["source_frame_refs"][:2],
        "measurement_refs": process["measurement_refs"][:2],
    }
    with pytest.raises(ClaimSupportError, match="continuous_process"):
        validate_claim_evidence(value, "continuous_process", two_static_samples)


def test_visual_manifest_cannot_waive_source_frames_or_actual_input_manifest() -> None:
    payload = manifest().to_dict()
    payload["coverage_semantics"]["source_frame_refs_required"] = False
    with pytest.raises(ValidationError, match="source_frame"):
        ProviderManifest.model_validate(payload)
    payload = manifest().to_dict()
    payload["coverage_semantics"]["actual_model_input_manifest_required"] = False
    with pytest.raises(ValidationError, match="actual_model_input"):
        ProviderManifest.model_validate(payload)


pytestmark = pytest.mark.unit
