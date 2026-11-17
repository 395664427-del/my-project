"""Offline citation resolver tests for 043 T029.

The fake resolver is the only data plane. Cross-tenant, cross-user, denied and
missing records deliberately have one indistinguishable 404 shape.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.citations import resolve_citation

MEDIA_SHA256 = "01" * 32
FRAME_SHA256 = "02" * 32
CLIP_SHA256 = "03" * 32


def _source_frame() -> dict:
    return {
        "source_id": "video_1",
        "stream_index": 0,
        "timebase_id": "decoded-timebase",
        "timebase_version": "timing-v1",
        "presentation_index": 12,
        "decode_index": 9,
        "pts_ticks": 12000,
        "codec_time_base": {"numerator": 1, "denominator": 1000},
        "source_start_pts_ticks": 0,
        "pts_time_s": 12.0,
        "normalized_t_s": 12.0,
        "frame_artifact_ref": {
            "artifact_id": "frame_12",
            "kind": "source_frame",
            "sha256": FRAME_SHA256,
        },
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }


def _citation() -> dict:
    return {
        "citation_id": "cit_frame_12",
        "claim_id": "clm_synthetic",
        "evidence_refs": [{"kind": "observation", "id": "obs_frame_12"}],
        "locators": [
            {
                "source_id": "video_1",
                "window": {
                    "t_start": 11.0,
                    "t_end": 13.0,
                    "timebase_id": "decoded-timebase",
                    "timebase_version": "timing-v1",
                },
                "frame_refs": [
                    {"t": 12.0, "frame_no": 12, "source_frame": _source_frame()}
                ],
                "roi": {
                    "kind": "full_frame",
                    "coordinate_space": "not_applicable",
                    "bbox": None,
                    "polygon": None,
                    "frame_width": None,
                    "frame_height": None,
                    "srid": None,
                    "target_entity_ids": [],
                    "target_tracklet_ids": [],
                },
                "artifact_ref": {
                    "artifact_id": "clip_11_13",
                    "kind": "clip",
                    "sha256": CLIP_SHA256,
                },
                "access_state": "not_checked",
            }
        ],
        "content_support": "not_checked",
        "verification_ids": [],
    }


class FakeResolver:
    def __init__(self) -> None:
        self.media = {
            ("tenant_a", "user_1", "video_1"): {
                "source_id": "video_1",
                "tenant_id": "tenant_a",
                "user_id": "user_1",
                "content_hash": MEDIA_SHA256,
                "timebase_id": "decoded-timebase",
                "timebase_version": "timing-v1",
            }
        }
        self.frames = {
            ("tenant_a", "user_1", "video_1", 12): _source_frame(),
        }
        self.artifacts = {
            ("tenant_a", "user_1", "clip_11_13"): _citation()["locators"][0]["artifact_ref"],
            ("tenant_a", "user_1", "frame_12"): _source_frame()["frame_artifact_ref"],
        }
        self.coverage = {
            ("tenant_a", "user_1", "video_1"): [
                {
                    "coverage_id": "cov_frame_12",
                    "record_status": "committed",
                    "semantic_status": "succeeded",
                    "partition": "inspected",
                    "measurement_validity": "not_applicable",
                    "timestamps": [{"t": 12.0, "frame_no": 12, "observation_id": "obs_frame_12"}],
                }
            ]
        }
        self.calls: list[tuple[str, str, str]] = []

    def resolve_media(self, *, tenant_id: str, user_id: str, source_id: str):
        self.calls.append(("media", tenant_id, user_id))
        return self.media.get((tenant_id, user_id, source_id))

    def resolve_frame(
        self, *, tenant_id: str, user_id: str, source_id: str, presentation_index: int
    ):
        self.calls.append(("frame", tenant_id, user_id))
        return self.frames.get((tenant_id, user_id, source_id, presentation_index))

    def resolve_artifact(self, *, tenant_id: str, user_id: str, artifact_id: str):
        self.calls.append(("artifact", tenant_id, user_id))
        return self.artifacts.get((tenant_id, user_id, artifact_id))

    def resolve_coverage(
        self,
        *,
        tenant_id: str,
        user_id: str,
        source_id: str,
        timebase_id: str,
        timebase_version: str,
        t_start: float,
        t_end: float,
    ):
        self.calls.append(("coverage", tenant_id, user_id))
        return self.coverage.get((tenant_id, user_id, source_id))


def _resolve(resolver: FakeResolver, citation: dict | None = None, **overrides):
    kwargs = {
        "tenant_id": "tenant_a",
        "user_id": "user_1",
        "resolver": resolver,
        "expected_media_hashes": {"video_1": MEDIA_SHA256},
    }
    kwargs.update(overrides)
    return resolve_citation(citation or _citation(), **kwargs)


def test_valid_citation_resolves_media_frame_artifact_and_successful_coverage() -> None:
    resolver = FakeResolver()
    result = _resolve(resolver)
    assert result.accessible is True
    assert result.status == "accessible"
    assert result.http_status == 200
    assert result.content_support == "not_checked"
    assert result.media_hashes == {"video_1": MEDIA_SHA256}
    assert result.violation_codes == []
    assert {call[0] for call in resolver.calls} == {"media", "frame", "artifact", "coverage"}
    assert all(call[1:] == ("tenant_a", "user_1") for call in resolver.calls)


@pytest.mark.parametrize(
    ("tenant_id", "user_id", "source_id"),
    [
        ("tenant_a", "user_1", "missing"),
        ("tenant_b", "user_1", "video_1"),
        ("tenant_a", "user_2", "video_1"),
    ],
)
def test_missing_cross_tenant_and_cross_user_have_identical_404(
    tenant_id: str, user_id: str, source_id: str
) -> None:
    resolver = FakeResolver()
    citation = _citation()
    citation["locators"][0]["source_id"] = source_id
    citation["locators"][0]["frame_refs"][0]["source_frame"]["source_id"] = source_id
    result = _resolve(resolver, citation, tenant_id=tenant_id, user_id=user_id)
    assert result.http_status == 404
    assert result.accessible is False
    assert result.status == "not_found"
    assert result.to_error() == {
        "status": 404,
        "error": {
            "code": "not_found",
            "message": {
                "zh": "证据不存在或不可访问",
                "en": "Evidence not found or inaccessible",
            },
        },
    }


def test_malformed_resolver_ownership_also_cannot_leak_a_record() -> None:
    resolver = FakeResolver()
    key = ("tenant_a", "user_1", "video_1")
    resolver.media[key] = {**resolver.media[key], "tenant_id": "tenant_b"}
    result = _resolve(resolver)
    assert result.status == "not_found"
    assert result.http_status == 404
    assert result.violation_codes == ["not_found"]


def test_media_hash_is_mandatory_and_must_match_the_resolved_bytes_identity() -> None:
    result = _resolve(FakeResolver(), expected_media_hashes={})
    assert result.accessible is False
    assert "media_hash_required" in result.violation_codes

    result = _resolve(FakeResolver(), expected_media_hashes={"video_1": "ff" * 32})
    assert result.accessible is False
    assert "media_hash_mismatch" in result.violation_codes


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ("frame_t", "frame_time_mismatch"),
        ("source_t", "frame_time_mismatch"),
        ("outside_window", "frame_outside_window"),
        ("window_timebase", "timebase_mismatch"),
        ("frame_timebase", "timebase_mismatch"),
        ("wrong_frame", "frame_not_found"),
        ("failed_decode", "frame_unavailable"),
        ("artifact_hash", "artifact_hash_mismatch"),
    ],
)
def test_wrong_time_frame_timebase_and_artifact_are_rejected(mutation: str, code: str) -> None:
    resolver = FakeResolver()
    citation = _citation()
    locator = citation["locators"][0]
    frame_ref = locator["frame_refs"][0]
    source_frame = frame_ref["source_frame"]
    if mutation == "frame_t":
        frame_ref["t"] = 12.1
    elif mutation == "source_t":
        source_frame["normalized_t_s"] = 12.1
    elif mutation == "outside_window":
        locator["window"]["t_end"] = 12.0
    elif mutation == "window_timebase":
        locator["window"]["timebase_version"] = "timing-v2"
    elif mutation == "frame_timebase":
        source_frame["timebase_version"] = "timing-v2"
    elif mutation == "wrong_frame":
        source_frame["presentation_index"] = 99
        frame_ref["frame_no"] = 99
    elif mutation == "failed_decode":
        source_frame["decode_status"] = "decode_error"
        source_frame["boundary_eligible"] = False
    elif mutation == "artifact_hash":
        locator["artifact_ref"]["sha256"] = "ff" * 32
    result = _resolve(resolver, citation)
    assert result.accessible is False
    assert code in result.violation_codes


def test_frame_record_must_be_the_same_actual_frame_not_only_an_existing_id() -> None:
    resolver = FakeResolver()
    actual = resolver.frames[("tenant_a", "user_1", "video_1", 12)]
    actual["normalized_t_s"] = 11.5
    result = _resolve(resolver)
    assert result.accessible is False
    assert "frame_time_mismatch" in result.violation_codes


@pytest.mark.parametrize(
    "coverage_mutation",
    ["failed", "pending", "withdrawn", "missing_frame", "unavailable"],
)
def test_failed_or_missing_coverage_never_becomes_accessible_evidence(
    coverage_mutation: str,
) -> None:
    resolver = FakeResolver()
    coverage = resolver.coverage[("tenant_a", "user_1", "video_1")][0]
    if coverage_mutation == "failed":
        coverage.update(partition="failed", semantic_status="failed")
    elif coverage_mutation == "pending":
        coverage["semantic_status"] = "pending"
    elif coverage_mutation == "withdrawn":
        coverage["record_status"] = "withdrawn"
    elif coverage_mutation == "missing_frame":
        coverage["timestamps"] = []
    elif coverage_mutation == "unavailable":
        resolver.coverage[("tenant_a", "user_1", "video_1")] = []
    result = _resolve(resolver)
    assert result.accessible is False
    assert "failed_coverage" in result.violation_codes


def test_any_bad_locator_rejects_the_whole_citation_atomically() -> None:
    citation = _citation()
    good = deepcopy(citation["locators"][0])
    citation["locators"].append(good)
    citation["locators"][1]["frame_refs"][0]["t"] = 12.5
    result = _resolve(FakeResolver(), citation)
    assert result.accessible is False
    assert result.resolved_locators == []
    assert result.content_support == "not_checked"


def test_resolver_failure_is_fail_closed_and_cannot_be_promoted_by_claimed_support() -> None:
    class BrokenResolver(FakeResolver):
        def resolve_frame(self, **kwargs):
            raise PermissionError("details that must not leak")

    citation = _citation()
    citation["content_support"] = "supported"
    result = _resolve(BrokenResolver(), citation)
    assert result.accessible is False
    assert result.status == "not_found"
    assert result.http_status == 404
    assert result.content_support == "not_checked"
    assert "details that must not leak" not in str(result.to_error())
