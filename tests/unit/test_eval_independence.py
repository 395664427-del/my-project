"""Offline TDD fixtures for 043 evaluation independence (T028).

All records are synthetic metadata. No media, platform database, report, model,
or real human witness is read by these tests.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.independence import (
    audit_case_independence,
    audit_dataset_independence,
    audit_execution_protocol,
    audit_history_manifest,
)
from panoptes.eval.investigation.schema import FRESH_FORBIDDEN_ARTIFACTS
from unit.test_eval_session_schema import (
    ARTIFACT_SHA256,
    ATTEMPT_MANIFEST_SHA256,
    HISTORY_SHA256,
    MEDIA_SHA256,
    make_case_payload,
    make_history_payload,
    make_history_ref,
    make_outcome_payload,
)


def _second_test_annotation(case: dict) -> None:
    second = deepcopy(case["annotations"][0])
    second.update(
        annotation_id="annotation_fixture_2",
        annotator_id="annotator-2",
        annotation_ref="offline/annotations/case_fixture_2.json",
    )
    case["annotations"].append(second)
    case["adjudication"] = {
        "status": "complete",
        "decision_ref": "offline/adjudication/case_fixture_2.json",
        "adjudicator_id": "adjudicator-1",
        "completed_at": "2026-11-16T01:08:00Z",
        "disagreement_refs": [],
    }


def _case(split: str, suffix: str) -> dict:
    case = make_case_payload()
    case["case_id"] = f"case_{suffix}"
    case["split"] = split
    case["source"]["source_video_id"] = f"video_{suffix}"
    case["source"]["source_group_id"] = f"group_{suffix}"
    case["source"]["scene_id"] = f"scene_{suffix}"
    case["source"]["capture_session_id"] = f"capture_{suffix}"
    case["source"]["independence_group_id"] = f"independence_{suffix}"
    case["source"]["sha256"] = f"{ord(suffix[0]):02x}" * 32
    if split == "test":
        _second_test_annotation(case)
    return case


def _fresh_protocol(*, arm_id: str = "unified") -> tuple[dict, dict]:
    outcome = make_outcome_payload()
    protocol = deepcopy(outcome["execution_protocol"])
    arm = deepcopy(outcome["arm"])
    arm["arm_id"] = arm_id
    return protocol, arm


def _current_manifest() -> dict:
    history = make_history_payload()["entries"][0]
    return {
        "manifest_ref": "offline/attempts/attempt_fresh_1.json",
        "sha256": ATTEMPT_MANIFEST_SHA256,
        "run_id": "run_fresh_1",
        "attempt_id": "attempt_fresh_1",
        "entries": [
            {
                "artifact_class": "current_attempt_observation",
                "artifact_ref": "offline/attempts/observation_1.json",
                "artifact_sha256": ARTIFACT_SHA256,
                "source_video_id": "video_fixture_1",
                "source_content_sha256": MEDIA_SHA256,
                "producer": deepcopy(history["producer"]),
                "parent_refs": ["raw_media:video_fixture_1"],
                "derived_from_raw_media": True,
            }
        ],
    }


def _longitudinal() -> tuple[dict, dict, dict]:
    protocol, arm = _fresh_protocol()
    protocol.update(
        mode="longitudinal_memory",
        preexisting_case_artifact_policy="allow_declared_history_only",
        history_manifest=make_history_ref(),
        accessed_artifact_classes=["raw_media", "preexisting_observation"],
    )
    arm["history_policy"].update(
        protocol_mode="longitudinal_memory",
        real_history=True,
        history_ref="offline/history/hist_case_1.json",
        history_manifest_sha256=HISTORY_SHA256,
    )
    return protocol, arm, make_history_payload()


def test_human_raw_media_gold_is_independent_but_platform_output_is_not() -> None:
    clean = audit_case_independence(make_case_payload())
    assert clean.case_independent is True
    assert clean.witness_leak_detected is False

    platform = make_case_payload()
    platform["split"] = "non_independent_regression"
    platform["independence"].update(
        independent=False,
        gold_origin="platform_regression",
        system_output_seen=True,
        platform_task_id="task_self",
        platform_report_id="report_self",
        witness_ids=["witness_self"],
    )
    result = audit_case_independence(platform)
    assert result.case_independent is False
    assert {"platform_report", "task_answer", "human_review_witness"}.issubset(
        result.violation_codes
    )
    assert result.witness_leak_detected is True


def test_dev_test_source_group_scene_and_hash_overlap_fail_closed() -> None:
    dev = _case("dev", "a")
    test = _case("test", "b")
    assert audit_dataset_independence([dev, test]).valid is True

    for field in ("source_video_id", "source_group_id", "scene_id", "sha256"):
        leaked = deepcopy(test)
        leaked["source"][field] = dev["source"][field]
        report = audit_dataset_independence([dev, leaked])
        assert report.valid is False, field
        assert "same_source_split_leak" in report.violation_codes, field


def test_near_duplicate_pair_across_dev_test_is_rejected() -> None:
    dev = _case("dev", "a")
    test = _case("test", "b")
    report = audit_dataset_independence(
        [dev, test], near_duplicate_pairs=[(test["case_id"], dev["case_id"])]
    )
    assert report.valid is False
    assert "near_duplicate_leak" in report.violation_codes


def test_platform_gold_cannot_be_smuggled_into_held_out_test() -> None:
    test = _case("test", "b")
    test["independence"]["gold_origin"] = "platform_regression"
    test["independence"]["independent"] = True
    result = audit_dataset_independence([_case("dev", "a"), test])
    assert result.valid is False
    assert "unapproved_exception" in result.violation_codes


@pytest.mark.parametrize("artifact_class", sorted(FRESH_FORBIDDEN_ARTIFACTS))
def test_every_preexisting_case_artifact_class_is_forbidden_in_fresh(
    artifact_class: str,
) -> None:
    protocol, arm = _fresh_protocol()
    protocol["accessed_artifact_classes"].append(artifact_class)
    result = audit_execution_protocol(protocol, arm=arm)
    assert result.protocol_valid is False
    assert result.independent_run is False
    assert result.certification_eligible is False
    assert result.protocol.forbidden_access_detected is True


@pytest.mark.parametrize(
    ("artifact_class", "independence_code"),
    [
        ("platform_report", "platform_report"),
        ("task_answer", "task_answer"),
        ("human_review_witness", "human_review_witness"),
        ("answer_like_memory", "answer_like_memory"),
    ],
)
def test_task_report_witness_and_answer_memory_injection_are_named(
    artifact_class: str, independence_code: str
) -> None:
    protocol, arm = _fresh_protocol()
    protocol["accessed_artifact_classes"].append(artifact_class)
    result = audit_execution_protocol(protocol, arm=arm)
    assert independence_code in result.independence.violation_codes
    if artifact_class == "human_review_witness":
        assert result.independence.witness_leak_detected is True


def test_current_attempt_raw_media_derivative_with_complete_provenance_passes() -> None:
    protocol, arm = _fresh_protocol()
    protocol.update(
        accessed_artifact_classes=["raw_media", "current_attempt_observation"],
        current_attempt_manifest_ref="offline/attempts/attempt_fresh_1.json",
        current_attempt_manifest_sha256=ATTEMPT_MANIFEST_SHA256,
    )
    result = audit_execution_protocol(
        protocol,
        arm=arm,
        current_attempt_manifest=_current_manifest(),
        expected_source_hashes={"video_fixture_1": MEDIA_SHA256},
        run_id="run_fresh_1",
        attempt_id="attempt_fresh_1",
    )
    assert result.protocol_valid is True
    assert result.independent_run is True


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_run",
        "wrong_attempt",
        "wrong_media_hash",
        "no_parent",
        "not_raw_derivative",
        "manifest_hash_mismatch",
        "artifact_class_not_accessed",
        "producer_missing",
    ],
)
def test_current_attempt_provenance_fails_closed(mutation: str) -> None:
    protocol, arm = _fresh_protocol()
    protocol.update(
        accessed_artifact_classes=["raw_media", "current_attempt_observation"],
        current_attempt_manifest_ref="offline/attempts/attempt_fresh_1.json",
        current_attempt_manifest_sha256=ATTEMPT_MANIFEST_SHA256,
    )
    manifest = _current_manifest()
    entry = manifest["entries"][0]
    if mutation == "wrong_run":
        manifest["run_id"] = "run_other"
    elif mutation == "wrong_attempt":
        manifest["attempt_id"] = "attempt_other"
    elif mutation == "wrong_media_hash":
        entry["source_content_sha256"] = "ff" * 32
    elif mutation == "no_parent":
        entry["parent_refs"] = []
    elif mutation == "not_raw_derivative":
        entry["derived_from_raw_media"] = False
    elif mutation == "manifest_hash_mismatch":
        manifest["sha256"] = "ee" * 32
    elif mutation == "artifact_class_not_accessed":
        entry["artifact_class"] = "current_attempt_measurement"
    elif mutation == "producer_missing":
        entry["producer"] = None

    result = audit_execution_protocol(
        protocol,
        arm=arm,
        current_attempt_manifest=manifest,
        expected_source_hashes={"video_fixture_1": MEDIA_SHA256},
    )
    assert result.protocol_valid is False
    assert result.independent_run is False
    assert "current_attempt_provenance_invalid" in result.protocol.violation_codes


def test_no_memory_is_not_a_valid_fresh_arm_and_no_index_blocks_both_indexes() -> None:
    protocol, arm = _fresh_protocol(arm_id="no_memory")
    result = audit_execution_protocol(protocol, arm=arm)
    assert result.protocol_valid is False
    assert "invalid_baseline_arm" in result.issues

    for index_class in ("preexisting_index", "current_attempt_index"):
        protocol, arm = _fresh_protocol(arm_id="no_index")
        protocol["accessed_artifact_classes"].append(index_class)
        if index_class == "current_attempt_index":
            protocol.update(
                current_attempt_artifact_policy="allow_except_index_and_catalog",
                current_attempt_manifest_ref="offline/attempts/attempt_fresh_1.json",
                current_attempt_manifest_sha256=ATTEMPT_MANIFEST_SHA256,
            )
        result = audit_execution_protocol(protocol, arm=arm)
        assert result.protocol_valid is False
        assert "forbidden_index_access" in result.protocol.violation_codes


def test_fresh_history_and_unreviewed_generic_assets_are_rejected() -> None:
    protocol, arm = _fresh_protocol()
    protocol["history_manifest"] = make_history_ref()
    result = audit_execution_protocol(protocol, arm=arm, history_manifest=make_history_payload())
    assert result.protocol_valid is False
    assert "undeclared_history" in result.protocol.violation_codes

    protocol, arm = _fresh_protocol()
    protocol.update(
        accessed_artifact_classes=["raw_media", "knowledge_pack"],
        generic_asset_manifest_ref="offline/assets/generic.json",
        generic_asset_manifest_sha256="05" * 32,
    )
    result = audit_execution_protocol(
        protocol,
        arm=arm,
        history_manifest=make_history_payload(),
        near_duplicate_asset_ids={"offline-generic-tool-schema"},
    )
    assert result.protocol_valid is False
    assert "generic_asset_case_leak" in result.protocol.violation_codes


def test_longitudinal_history_is_valid_but_never_fresh_certification() -> None:
    protocol, arm, history = _longitudinal()
    entry = history["entries"][0]
    result = audit_execution_protocol(
        protocol,
        arm=arm,
        history_manifest=history,
        expected_source_hashes={"video_fixture_1": MEDIA_SHA256},
        expected_fingerprints={"video_fixture_1": entry["fingerprint"]},
        accessed_history_ids=["he_observation_1"],
    )
    assert result.protocol_valid is True
    assert result.independent_run is False
    assert result.certification_eligible is False


def test_longitudinal_history_ref_must_match_the_arm_binding() -> None:
    protocol, arm, history = _longitudinal()
    arm["history_policy"]["history_manifest_sha256"] = "ff" * 32
    result = audit_execution_protocol(
        protocol,
        arm=arm,
        history_manifest=history,
        accessed_history_ids=["he_observation_1"],
    )
    assert result.protocol_valid is False
    assert "history_arm_binding_mismatch" in result.issues


def test_history_stale_index_fingerprint_is_invalid() -> None:
    history = make_history_payload()
    fingerprint = deepcopy(history["entries"][0]["fingerprint"])
    fingerprint["index_version"] = "index-v2-newer"
    result = audit_history_manifest(
        history,
        expected_fingerprints={"video_fixture_1": fingerprint},
        accessed_history_ids=["he_observation_1"],
    )
    assert result.valid is False
    assert "history_provenance_invalid" in result.violation_codes
    assert "stale_fingerprint:index_version" in result.issues


def test_withdrawn_history_cannot_be_read_even_with_a_complete_manifest() -> None:
    history = make_history_payload()
    history["entries"][0].update(
        withdrawn=True,
        validity="withdrawn",
        access_policy="review_only",
    )
    result = audit_history_manifest(history, accessed_history_ids=["he_observation_1"])
    assert result.valid is False
    assert "withdrawn_memory_access" in result.violation_codes


def test_unapproved_negative_memory_cannot_change_a_longitudinal_run() -> None:
    history = make_history_payload()
    history["entries"][0].update(
        artifact_kind="negative_memory",
        answer_like=True,
        approval_status="pending_review",
    )
    result = audit_history_manifest(history, accessed_history_ids=["he_observation_1"])
    assert result.valid is False
    assert "unapproved_memory_access" in result.violation_codes


def test_history_gold_access_undeclared_reads_and_empty_history_fail() -> None:
    history = make_history_payload()
    history["entries"][0]["gold_witness_access"] = True
    result = audit_history_manifest(history)
    assert result.valid is False
    assert "gold_related_history" in result.violation_codes

    result = audit_history_manifest(make_history_payload(), accessed_history_ids=["he_not_declared"])
    assert result.valid is False
    assert "undeclared_history" in result.violation_codes

    empty = make_history_payload()
    empty["entries"] = []
    result = audit_history_manifest(empty)
    assert result.valid is False
    assert "history_provenance_invalid" in result.violation_codes
