"""043 T140/T143: built-in gaps and explicitly isolated offline fakes."""
from __future__ import annotations

import pytest

from panoptes.providers.base import (
    CapabilityGapError,
    ClaimSupportError,
    ProviderAdmissionError,
    ProviderRequest,
    RequestBudget,
)
from panoptes.providers.builtin import (
    builtin_registry,
    offline_fake_arguments,
    offline_fake_provider,
)
from panoptes.providers.manifest import ProviderCapability


def request(capability: ProviderCapability, *, purpose: str = "evaluation") -> ProviderRequest:
    return ProviderRequest(
        invocation_id=f"call_{capability.value}_{purpose}",
        tenant_id="tenant_demo",
        user_id="user_demo",
        question_id="q_demo",
        arguments=offline_fake_arguments(capability),
        idempotency_key=f"demo.{capability.value}.{purpose}",
        purpose=purpose,
        budget=RequestBudget(timeout_s=2.0),
    )


def test_default_builtin_catalog_has_four_structured_gaps_not_fake_production_providers() -> None:
    registry = builtin_registry()
    projections = registry.projection()
    assert len(projections) == 4
    assert {item["capability"] for item in projections} == set(ProviderCapability)
    for item in projections:
        assert item["availability"] == "capability_gap"
        assert item["provider_id"] is None
        assert item["certified_eligible"] is False
        assert item["gap"]["message"]["zh"]
        assert item["gap"]["message"]["en"]
        assert item["gap"]["alternatives"]


def test_gap_is_typed_bilingual_and_actionable() -> None:
    registry = builtin_registry()
    with pytest.raises(CapabilityGapError) as caught:
        registry.resolve(ProviderCapability.REFERRING_OPEN_VOCABULARY.capability_id)
    gap = caught.value.gap.to_dict()
    assert gap["code"] == "provider_missing"
    assert gap["capability"] == ProviderCapability.REFERRING_OPEN_VOCABULARY.value
    assert gap["required_provider_kind"] == "referring_expression"
    assert gap["required_claim_support"]["presence_only"] == "supported"
    assert gap["not_satisfied_by"] == ["closed_set_labels", "generic_embeddings", "static_contact"]
    assert gap["message"] != gap["alternatives"][0]


@pytest.mark.parametrize("capability", list(ProviderCapability))
def test_offline_fake_runs_only_in_evaluation_and_never_becomes_real_attestation(
    capability: ProviderCapability,
) -> None:
    provider = offline_fake_provider(capability)
    assert provider.manifest.status == "evaluation_only"
    result = provider.invoke(request(capability))
    assert result.status == "succeeded"
    assert result.output is not None
    assert result.output["synthetic"] is True
    assert result.execution_kind == "offline_fake"
    assert result.merge_scope == "evaluation_only"
    assert result.certified_eligible is False
    assert result.controlled_baseline_eligible is False
    with pytest.raises(ProviderAdmissionError, match="offline_fake|real"):
        result.provider_attestation()
    with pytest.raises(ClaimSupportError, match="certified"):
        result.assert_claim(provider.manifest, "presence_only", certified=True)


@pytest.mark.parametrize("purpose", ["production", "certified"])
def test_offline_fake_cannot_enter_production_or_certified_paths(purpose: str) -> None:
    provider = offline_fake_provider(ProviderCapability.INTERACTION_MEASUREMENT)
    with pytest.raises(ProviderAdmissionError, match="evaluation_only"):
        provider.invoke(request(ProviderCapability.INTERACTION_MEASUREMENT, purpose=purpose))


def test_evaluation_registry_does_not_leak_fake_into_production_projection() -> None:
    registry = builtin_registry(include_evaluation_fakes=True)
    evaluation = registry.projection(purpose="evaluation")
    assert len(evaluation) == 4
    assert all(item["availability"] == "evaluation_only" for item in evaluation)
    assert all(item["provider_id"] for item in evaluation)

    production = registry.projection(purpose="production")
    assert len(production) == 4
    assert all(item["availability"] == "capability_gap" for item in production)
    with pytest.raises(CapabilityGapError):
        registry.resolve(ProviderCapability.VISUAL_QUALITY.capability_id, purpose="production")
    assert registry.resolve(ProviderCapability.VISUAL_QUALITY.capability_id, purpose="evaluation")


def test_offline_fake_arguments_are_capability_typed_and_isolated_between_calls() -> None:
    first = offline_fake_arguments(ProviderCapability.REFERRING_OPEN_VOCABULARY)
    second = offline_fake_arguments(ProviderCapability.REFERRING_OPEN_VOCABULARY)
    assert first == second
    assert first is not second
    first["query"] = "mutated"
    assert second["query"] != "mutated"
    pair = offline_fake_arguments(ProviderCapability.INTERACTION_MEASUREMENT)["target_pair"]
    assert pair["left_track_id"] != pair["right_track_id"]
    with pytest.raises(ValueError, match="capability"):
        offline_fake_arguments("not-a-capability")


pytestmark = pytest.mark.unit
