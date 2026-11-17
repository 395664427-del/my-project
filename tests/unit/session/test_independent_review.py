"""T109/T114: provenance-based independent evidence, never answer similarity.

These synthetic fixtures test mechanism only.  They are not model-quality,
accuracy, recall, or independent-GT results.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError

from panoptes.agent.session.independence import (
    EvidenceProvenance,
    EvidenceRecord,
    assess_independent_set,
    canonical_sha256,
    classify_independence,
)

pytestmark = pytest.mark.unit


def _hash(value: str) -> str:
    return canonical_sha256({"fixture": value})


def _producer(
    *,
    kind: str = "model",
    actor: str = "run-original",
    provider: str = "provider-a",
    model: str | None = None,
    prompt: str = "prompt-a",
    context: str = "context-a",
    method: str = "vlm.observe@1",
    sensor: str | None = "camera-a",
) -> EvidenceProvenance:
    if kind == "model":
        model = model or "model-a"
    return EvidenceProvenance(
        kind=kind,
        actor_id=actor,
        provider_id=provider,
        model_id=model,
        prompt_hash=_hash(prompt) if kind == "model" else None,
        context_hash=_hash(context),
        method_id=method,
        sensor_id=sensor,
    )


def _evidence(
    evidence_id: str = "evd_original",
    *,
    provenance: EvidenceProvenance | None = None,
    source: str = "source-a",
    output: str | None = None,
    observed: tuple[str, ...] = ("raw-frame-a",),
    derived_ids: tuple[str, ...] = (),
    derived_outputs: tuple[str, ...] = (),
    validity: str = "valid",
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=evidence_id,
        provenance=provenance or _producer(),
        source_content_hash=_hash(source),
        output_content_hash=_hash(output or evidence_id),
        observed_artifact_hashes=tuple(_hash(item) for item in observed),
        derived_from_evidence_ids=derived_ids,
        derived_from_output_hashes=tuple(_hash(item) for item in derived_outputs),
        validity=validity,
    )


def _model_reviewer(**changes: Any) -> EvidenceRecord:
    values: dict[str, Any] = {
        "kind": "model",
        "actor": "run-reviewer",
        "provider": "provider-b",
        "model": "model-b",
        "prompt": "prompt-b",
        "context": "context-b",
        "method": "vlm.review@2",
        "sensor": "camera-a",
    }
    record_keys = {"source", "output", "observed", "derived_ids", "derived_outputs", "validity"}
    record_values = {key: changes.pop(key) for key in tuple(changes) if key in record_keys}
    values.update(changes)
    record_values.setdefault("output", "reviewer-output")
    return _evidence("evd_reviewer", provenance=_producer(**values), **record_values)


def test_different_model_and_context_is_independent_with_full_hash_provenance() -> None:
    original = _evidence()
    reviewer = _model_reviewer()

    result = classify_independence(original, reviewer)

    assert result.status == "independent"
    assert result.basis == "different_model"
    assert result.independent is True
    payload = result.verification_payload()
    provenance = payload["candidate"]["provenance"]
    assert provenance["provider_id"] == "provider-b"
    assert provenance["model_id"] == "model-b"
    assert provenance["provider_hash"] == reviewer.provenance.provider_hash
    assert provenance["model_hash"] == reviewer.provenance.model_hash
    assert len(provenance["provider_hash"]) == 64
    assert len(provenance["model_hash"]) == 64
    assert provenance["prompt_hash"] == _hash("prompt-b")
    assert provenance["context_hash"] == _hash("context-b")
    assert payload["original"]["output_content_hash"] == original.output_content_hash
    assert payload["candidate"]["output_content_hash"] == reviewer.output_content_hash
    assert result.reason.text.zh and result.reason.text.en


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"provider": "provider-a", "model": "model-a", "context": "context-a"}, "same_model_same_context"),
        ({"model": "model-a", "prompt": "prompt-new", "context": "context-a"}, "same_model_same_context"),
        ({"model": "model-a", "provider": "provider-new", "context": "context-new"}, "same_model"),
        ({"model": "model-a", "method": "vlm.completely-new-method@9"}, "same_model"),
        ({"context": "context-a", "prompt": "prompt-new", "method": "vlm.review@2"}, "same_context"),
        ({"model": "model-a", "provider": "provider-b"}, "same_model"),
    ],
)
def test_same_model_or_same_context_cannot_be_laundered_into_independence(
    changes: dict[str, Any], reason: str
) -> None:
    result = classify_independence(_evidence(), _model_reviewer(**changes))

    assert result.status == "not_independent"
    assert result.reason_code == reason
    assert result.basis == "not_applicable"
    assert result.independent is False


def test_different_measurement_method_is_independent_even_on_same_raw_media() -> None:
    reviewer = _evidence(
        "evd_measurement",
        provenance=_producer(
            kind="measurement",
            actor="measurement-run",
            provider="local-cv",
            method="geometry.contact@3",
        ),
        output="measurement-output",
    )

    result = classify_independence(_evidence(), reviewer)

    assert result.status == "independent"
    assert result.basis == "different_method"


def test_repeating_same_method_with_new_run_id_adds_no_independent_evidence() -> None:
    reviewer = _evidence(
        "evd_measurement_repeat",
        provenance=_producer(
            kind="measurement",
            actor="another-run",
            provider="local-cv",
            method="vlm.observe@1",
        ),
    )

    result = classify_independence(_evidence(), reviewer)

    assert result.status == "not_independent"
    assert result.reason_code == "no_independent_basis"


def test_different_physical_sensor_can_be_independent_with_same_model() -> None:
    reviewer = _model_reviewer(
        provider="provider-a",
        model="model-a",
        context="context-a",
        sensor="camera-b",
    )
    reviewer = reviewer.model_copy(update={"source_content_hash": _hash("source-b")})

    result = classify_independence(_evidence(), reviewer)

    assert result.status == "independent"
    assert result.basis == "different_sensor"


def test_sensor_relabel_of_same_content_is_not_a_new_sensor() -> None:
    reviewer = _evidence(
        "evd_sensor_copy",
        provenance=_producer(
            kind="measurement",
            actor="sensor-copy",
            provider="local-cv",
            method="vlm.observe@1",
            sensor="camera-b",
        ),
    )

    result = classify_independence(_evidence(), reviewer)

    assert result.status == "not_independent"
    assert result.reason_code == "duplicate_sensor_source"


def test_human_raw_artifact_review_is_independent_but_same_human_repeat_is_not() -> None:
    human = _producer(
        kind="human",
        actor="reviewer-human-1",
        provider="human-review",
        context="human-raw-read",
        method="human.pixel-review@1",
    )
    original_human = _evidence("evd_human_original", provenance=human, output="human-first")
    repeated = _evidence("evd_human_repeat", provenance=human, output="human-repeat")

    assert classify_independence(_evidence(), repeated).basis == "human_review"
    rejected = classify_independence(original_human, repeated)
    assert rejected.status == "not_independent"
    assert rejected.reason_code == "same_actor"


def test_tested_output_and_exact_copy_are_never_independent() -> None:
    original = _evidence()

    same = classify_independence(original, original)
    copy = classify_independence(original, original.model_copy(update={"evidence_id": "evd_copy"}))

    assert same.reason_code == "tested_output_reuse"
    assert copy.reason_code == "duplicate_output"
    assert not same.independent and not copy.independent


def test_tested_output_cannot_be_reviewer_input_evidence() -> None:
    original = _evidence()
    reviewer = _model_reviewer(observed=("raw-frame-a", "evd_original"))

    result = classify_independence(original, reviewer)

    assert result.status == "not_independent"
    assert result.reason_code == "tested_output_as_input"


@pytest.mark.parametrize("lineage", ["id", "hash"])
def test_tested_output_derivatives_are_not_independent(lineage: str) -> None:
    original = _evidence()
    reviewer = _model_reviewer(
        derived_ids=("evd_original",) if lineage == "id" else (),
        derived_outputs=("evd_original",) if lineage == "hash" else (),
    )

    result = classify_independence(original, reviewer)

    assert result.status == "not_independent"
    assert result.reason_code == "tested_output_derivative"


def test_invalid_or_unknown_candidate_validity_cannot_count() -> None:
    for validity in ("invalid", "unknown"):
        result = classify_independence(_evidence(), _model_reviewer(validity=validity))
        assert result.status == "not_independent"
        assert result.reason_code == "invalid_evidence"


def test_missing_or_malformed_provenance_fails_closed_instead_of_raising() -> None:
    reviewer = _model_reviewer().model_dump(mode="python")
    del reviewer["provenance"]["prompt_hash"]

    result = classify_independence(_evidence(), reviewer)

    assert result.status == "not_independent"
    assert result.reason_code == "invalid_provenance"
    assert result.candidate_provenance is None

    malformed = _model_reviewer().model_dump(mode="python")
    malformed["provenance"]["context_hash"] = "not-a-sha256"
    assert classify_independence(_evidence(), malformed).reason_code == "invalid_provenance"


def test_raw_observation_is_required_for_model_and_human_review() -> None:
    payload = _model_reviewer().model_dump(mode="python")
    payload["observed_artifact_hashes"] = []
    with pytest.raises(ValidationError, match="at least 1"):
        EvidenceRecord.model_validate(payload)

    with pytest.raises(ValidationError, match="model_id and prompt_hash"):
        EvidenceProvenance(
            kind="model",
            actor_id="run",
            provider_id="provider",
            context_hash=_hash("context"),
            method_id="vlm.review@1",
        )


def test_set_count_deduplicates_against_original_and_already_accepted_candidates() -> None:
    original = _evidence()
    different_model = _model_reviewer()
    same_model_new_context = _model_reviewer(model="model-a", context="context-c").model_copy(update={
        "evidence_id": "evd_same_model",
        "output_content_hash": _hash("same-model-output"),
    })
    repeated_model_b = _model_reviewer().model_copy(update={
        "evidence_id": "evd_reviewer_repeat",
        "output_content_hash": _hash("reviewer-repeat"),
    })
    measurement = _evidence(
        "evd_measurement",
        provenance=_producer(kind="measurement", actor="measure", provider="local", method="cv.measure@1"),
    )
    other_sensor = _model_reviewer(
        provider="provider-a", model="model-a", context="context-a", sensor="camera-b"
    ).model_copy(update={
        "evidence_id": "evd_other_sensor",
        "source_content_hash": _hash("source-b"),
        "output_content_hash": _hash("sensor-output"),
    })
    human = _evidence(
        "evd_human",
        provenance=_producer(
            kind="human", actor="human-1", provider="human", method="human.raw-review@1", context="human-context"
        ),
    )

    result = assess_independent_set(
        original,
        [different_model, same_model_new_context, repeated_model_b, measurement, other_sensor, human],
    )

    assert result.accepted_evidence_ids == (
        "evd_reviewer", "evd_measurement", "evd_other_sensor", "evd_human"
    )
    assert result.rejected_evidence_ids == ("evd_same_model", "evd_reviewer_repeat")
    assert result.independent_count == 4
    assert result.assessments[2].reason_code == "same_model_same_context"
    assert result.assessments[2].original_evidence_id == "evd_reviewer"


def test_set_count_keeps_invalid_provenance_in_denominator_but_never_accepted() -> None:
    malformed = deepcopy(_model_reviewer().model_dump(mode="python"))
    malformed["provenance"]["model_id"] = None

    result = assess_independent_set(_evidence(), [malformed, _model_reviewer()])

    assert result.independent_count == 1
    assert result.rejected_evidence_ids == ("evd_reviewer",)
    assert result.assessments[0].reason_code == "invalid_provenance"
    assert result.accepted_evidence_ids == ("evd_reviewer",)


def test_canonical_hash_is_order_independent_and_content_sensitive() -> None:
    assert canonical_sha256({"b": 2, "a": 1}) == canonical_sha256({"a": 1, "b": 2})
    assert canonical_sha256({"a": 1}) != canonical_sha256({"a": 2})
