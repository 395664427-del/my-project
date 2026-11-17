"""Offline, resolver-backed citation access validation for 043 (T029).

This module proves that a citation resolves to the same authorized media, source
frames, artifacts and successful coverage. It never opens media, queries a
platform database or infers semantic support from accessibility. Content support
is deliberately left ``not_checked`` for the independent review layer.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal, Mapping, Protocol

from pydantic import Field, StrictBool, StrictInt

from .schema import ContractModel

_SHA256 = re.compile(r"^[A-Fa-f0-9]{64}$")
_NOT_FOUND_ERROR = {
    "status": 404,
    "error": {
        "code": "not_found",
        "message": {
            "zh": "证据不存在或不可访问",
            "en": "Evidence not found or inaccessible",
        },
    },
}


class CitationResolver(Protocol):
    """Authorization-scoped read port; every method receives tenant *and* user.

    ``None`` means missing, denied or otherwise unavailable. Implementations
    must not return another principal's record and let the caller filter it;
    the additional ownership checks below are defence in depth only.
    """

    def resolve_media(self, *, tenant_id: str, user_id: str, source_id: str) -> Mapping[str, Any] | None: ...

    def resolve_frame(
        self,
        *,
        tenant_id: str,
        user_id: str,
        source_id: str,
        presentation_index: int,
    ) -> Mapping[str, Any] | None: ...

    def resolve_artifact(
        self, *, tenant_id: str, user_id: str, artifact_id: str
    ) -> Mapping[str, Any] | None: ...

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
    ) -> list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...] | None: ...


class CitationResolution(ContractModel):
    """Atomic resolution result; ``content_support`` is never promoted here."""

    citation_id: str
    claim_id: str | None = None
    accessible: StrictBool
    status: Literal["accessible", "rejected", "not_found"]
    http_status: StrictInt
    violation_codes: list[str] = Field(default_factory=list)
    resolved_locators: list[dict[str, Any]] = Field(default_factory=list)
    media_hashes: dict[str, str] = Field(default_factory=dict)
    content_support: Literal["not_checked"] = "not_checked"
    error_code: str | None = None

    def to_error(self) -> dict[str, Any]:
        """Return the same non-enumerating 404 shape for every missing/deny path."""

        if self.status != "not_found":
            return {
                "status": self.http_status,
                "error": {
                    "code": "invalid_citation",
                    "message": {
                        "zh": "证据引用未通过完整性校验",
                        "en": "Evidence citation failed integrity validation",
                    },
                    "details": {"violation_codes": list(self.violation_codes)},
                },
            }
        # Deep-copy the small constant so callers cannot mutate module state.
        return {
            "status": 404,
            "error": {
                "code": "not_found",
                "message": {
                    "zh": "证据不存在或不可访问",
                    "en": "Evidence not found or inaccessible",
                },
            },
        }


def _not_found(citation_id: str, claim_id: str | None, *, code: str = "not_found") -> CitationResolution:
    return CitationResolution(
        citation_id=citation_id,
        claim_id=claim_id,
        accessible=False,
        status="not_found",
        http_status=404,
        violation_codes=[code],
        error_code="not_found",
    )


def _reject(citation_id: str, claim_id: str | None, codes: list[str] | tuple[str, ...]) -> CitationResolution:
    unique = list(dict.fromkeys(codes))
    return CitationResolution(
        citation_id=citation_id,
        claim_id=claim_id,
        accessible=False,
        status="rejected",
        http_status=422,
        violation_codes=unique or ["invalid_citation"],
        error_code="rejected",
    )


def _mapping(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _owned(record: Mapping[str, Any], tenant_id: str, user_id: str) -> bool:
    return record.get("tenant_id", tenant_id) == tenant_id and record.get("user_id", user_id) == user_id


def _valid_hash(value: Any) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _close(left: Any, right: Any, tolerance: float) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    try:
        first, second = float(left), float(right)
    except (TypeError, ValueError):
        return False
    return math.isfinite(first) and math.isfinite(second) and math.isclose(
        first, second, rel_tol=0.0, abs_tol=tolerance
    )


def _resolver_call(function: Any, **kwargs: Any) -> Mapping[str, Any] | list[Any] | tuple[Any, ...] | None:
    """Resolver errors are unavailable, never successful or diagnostic responses."""

    try:
        return function(**kwargs)
    except Exception:
        return None


def _artifact_matches(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> bool:
    return (
        expected.get("artifact_id") == actual.get("artifact_id")
        and _valid_hash(expected.get("sha256"))
        and str(expected.get("sha256")).lower() == str(actual.get("sha256", "")).lower()
    )


def _successful_coverage(coverage: Any) -> list[Mapping[str, Any]]:
    if not isinstance(coverage, (list, tuple)):
        return []
    successful: list[Mapping[str, Any]] = []
    for item in coverage:
        if not isinstance(item, Mapping):
            continue
        if item.get("record_status", "committed") != "committed":
            continue
        if item.get("semantic_status") not in {"succeeded", "not_applicable"}:
            continue
        if item.get("partition") in {"failed", "unknown"}:
            continue
        if item.get("partition") == "measured" and item.get("measurement_validity") != "valid":
            continue
        successful.append(item)
    return successful


def _frame_has_coverage(records: list[Mapping[str, Any]], *, t: float, frame_no: int, tolerance: float) -> bool:
    for record in records:
        timestamps = record.get("timestamps")
        if not isinstance(timestamps, (list, tuple)):
            continue
        for point in timestamps:
            if not isinstance(point, Mapping) or not _close(point.get("t"), t, tolerance):
                continue
            point_frame = point.get("frame_no")
            if point_frame is None or point_frame == frame_no:
                return True
    return False


def resolve_citation(
    citation: Mapping[str, Any],
    *,
    tenant_id: str,
    user_id: str,
    resolver: CitationResolver,
    expected_media_hashes: Mapping[str, str] | None = None,
    time_tolerance_s: float = 1e-6,
) -> CitationResolution:
    """Resolve one citation atomically through injected, scoped read ports.

    ``expected_media_hashes`` binds source ids to the trusted evaluation-media
    identities. A locator may instead carry ``media_content_sha256`` (or the
    legacy ``media_sha256`` spelling). Missing hashes fail closed. Any invalid
    locator invalidates the entire citation; successful locators are not used to
    hide another failed or unauthorized locator.
    """

    citation_id = str(citation.get("citation_id", "")) if isinstance(citation, Mapping) else ""
    claim_id_value = citation.get("claim_id") if isinstance(citation, Mapping) else None
    claim_id = str(claim_id_value) if claim_id_value is not None else None
    if not isinstance(citation, Mapping) or not citation_id:
        return _reject(citation_id, claim_id, ["invalid_citation"])
    if not tenant_id or not user_id or time_tolerance_s < 0 or not math.isfinite(time_tolerance_s):
        return _reject(citation_id, claim_id, ["invalid_principal_or_tolerance"])

    expected_hashes = expected_media_hashes or {}
    declared_hashes = citation.get("media_hashes")
    if not isinstance(declared_hashes, Mapping):
        declared_hashes = {}
    locators = citation.get("locators")
    if not isinstance(locators, (list, tuple)) or not locators:
        return _reject(citation_id, claim_id, ["invalid_citation"])

    resolved_locators: list[dict[str, Any]] = []
    resolved_media_hashes: dict[str, str] = {}
    for locator_value in locators:
        locator = _mapping(locator_value)
        if locator is None:
            return _reject(citation_id, claim_id, ["invalid_citation"])
        source_id = locator.get("source_id")
        if not isinstance(source_id, str) or not source_id:
            return _reject(citation_id, claim_id, ["invalid_citation"])

        media = _mapping(
            _resolver_call(
                resolver.resolve_media,
                tenant_id=tenant_id,
                user_id=user_id,
                source_id=source_id,
            )
        )
        if media is None or media.get("source_id", source_id) != source_id or not _owned(media, tenant_id, user_id):
            return _not_found(citation_id, claim_id)

        expected_hash = (
            expected_hashes.get(source_id)
            or locator.get("media_content_sha256")
            or locator.get("media_sha256")
            or declared_hashes.get(source_id)
        )
        actual_hash = media.get("content_hash") or media.get("media_content_sha256") or media.get("sha256")
        if not _valid_hash(expected_hash) or not _valid_hash(actual_hash):
            return _reject(citation_id, claim_id, ["media_hash_required"])
        if str(expected_hash).lower() != str(actual_hash).lower():
            return _reject(citation_id, claim_id, ["media_hash_mismatch"])

        window = _mapping(locator.get("window"))
        if window is None:
            return _reject(citation_id, claim_id, ["invalid_window"])
        timebase_id = window.get("timebase_id")
        timebase_version = window.get("timebase_version")
        try:
            t_start = float(window.get("t_start"))
            t_end = float(window.get("t_end"))
        except (TypeError, ValueError):
            return _reject(citation_id, claim_id, ["invalid_window"])
        if (
            not timebase_id
            or not timebase_version
            or not math.isfinite(t_start)
            or not math.isfinite(t_end)
            or t_start < 0
            or t_start >= t_end
        ):
            return _reject(citation_id, claim_id, ["invalid_window"])
        if (
            media.get("timebase_id", timebase_id) != timebase_id
            or media.get("timebase_version", timebase_version) != timebase_version
        ):
            return _reject(citation_id, claim_id, ["timebase_mismatch"])

        artifact_ref = _mapping(locator.get("artifact_ref"))
        if locator.get("artifact_ref") is not None and artifact_ref is None:
            return _reject(citation_id, claim_id, ["invalid_artifact_ref"])
        if artifact_ref is not None:
            artifact_id = artifact_ref.get("artifact_id")
            if not isinstance(artifact_id, str) or not artifact_id:
                return _reject(citation_id, claim_id, ["invalid_artifact_ref"])
            artifact = _mapping(
                _resolver_call(
                    resolver.resolve_artifact,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    artifact_id=artifact_id,
                )
            )
            if artifact is None or not _owned(artifact, tenant_id, user_id):
                return _not_found(citation_id, claim_id)
            if not _artifact_matches(artifact_ref, artifact):
                return _reject(citation_id, claim_id, ["artifact_hash_mismatch"])

        coverage_value = _resolver_call(
            resolver.resolve_coverage,
            tenant_id=tenant_id,
            user_id=user_id,
            source_id=source_id,
            timebase_id=timebase_id,
            timebase_version=timebase_version,
            t_start=t_start,
            t_end=t_end,
        )
        if coverage_value is None:
            return _not_found(citation_id, claim_id)
        successful_coverage = _successful_coverage(coverage_value)

        frame_refs = locator.get("frame_refs")
        if not isinstance(frame_refs, (list, tuple)) or not frame_refs:
            return _reject(citation_id, claim_id, ["frame_not_found"])
        resolved_frames: list[dict[str, Any]] = []
        for frame_ref_value in frame_refs:
            frame_ref = _mapping(frame_ref_value)
            source_frame = _mapping(frame_ref.get("source_frame")) if frame_ref else None
            if frame_ref is None or source_frame is None:
                return _reject(citation_id, claim_id, ["frame_not_found"])
            if (
                source_frame.get("source_id") != source_id
                or source_frame.get("timebase_id") != timebase_id
                or source_frame.get("timebase_version") != timebase_version
            ):
                return _reject(citation_id, claim_id, ["timebase_mismatch"])
            if source_frame.get("decode_status") != "decoded":
                return _reject(citation_id, claim_id, ["frame_unavailable"])
            presentation_index = source_frame.get("presentation_index")
            if type(presentation_index) is not int or presentation_index < 0:
                return _reject(citation_id, claim_id, ["frame_not_found"])
            if frame_ref.get("frame_no") is not None and frame_ref.get("frame_no") != presentation_index:
                return _reject(citation_id, claim_id, ["frame_not_found"])
            t = frame_ref.get("t")
            if not _close(t, source_frame.get("normalized_t_s"), time_tolerance_s):
                return _reject(citation_id, claim_id, ["frame_time_mismatch"])
            try:
                numeric_t = float(t)
            except (TypeError, ValueError):
                return _reject(citation_id, claim_id, ["frame_time_mismatch"])
            if not t_start <= numeric_t < t_end:
                return _reject(citation_id, claim_id, ["frame_outside_window"])

            actual_frame = _mapping(
                _resolver_call(
                    resolver.resolve_frame,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    source_id=source_id,
                    presentation_index=presentation_index,
                )
            )
            if actual_frame is None or not _owned(actual_frame, tenant_id, user_id):
                return _not_found(citation_id, claim_id, code="frame_not_found")
            if actual_frame.get("decode_status") != "decoded":
                return _reject(citation_id, claim_id, ["frame_unavailable"])
            if (
                actual_frame.get("source_id") != source_id
                or actual_frame.get("timebase_id") != timebase_id
                or actual_frame.get("timebase_version") != timebase_version
                or actual_frame.get("presentation_index") != presentation_index
            ):
                return _reject(citation_id, claim_id, ["timebase_mismatch"])
            if not _close(actual_frame.get("normalized_t_s"), numeric_t, time_tolerance_s):
                return _reject(citation_id, claim_id, ["frame_time_mismatch"])

            frame_artifact_ref = _mapping(source_frame.get("frame_artifact_ref"))
            actual_frame_artifact_ref = _mapping(actual_frame.get("frame_artifact_ref"))
            if frame_artifact_ref is None or actual_frame_artifact_ref is None:
                return _reject(citation_id, claim_id, ["frame_unavailable"])
            if not _artifact_matches(frame_artifact_ref, actual_frame_artifact_ref):
                return _reject(citation_id, claim_id, ["artifact_hash_mismatch"])
            frame_artifact = _mapping(
                _resolver_call(
                    resolver.resolve_artifact,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    artifact_id=str(frame_artifact_ref.get("artifact_id", "")),
                )
            )
            if frame_artifact is None or not _owned(frame_artifact, tenant_id, user_id):
                return _not_found(citation_id, claim_id)
            if not _artifact_matches(frame_artifact_ref, frame_artifact):
                return _reject(citation_id, claim_id, ["artifact_hash_mismatch"])

            if not _frame_has_coverage(
                successful_coverage,
                t=numeric_t,
                frame_no=presentation_index,
                tolerance=time_tolerance_s,
            ):
                return _reject(citation_id, claim_id, ["failed_coverage"])
            resolved_frame = dict(frame_ref)
            resolved_frame["source_frame"] = dict(actual_frame)
            resolved_frames.append(resolved_frame)

        resolved = dict(locator)
        resolved["frame_refs"] = resolved_frames
        resolved["access_state"] = "accessible"
        resolved_locators.append(resolved)
        resolved_media_hashes[source_id] = str(actual_hash).lower()

    return CitationResolution(
        citation_id=citation_id,
        claim_id=claim_id,
        accessible=True,
        status="accessible",
        http_status=200,
        resolved_locators=resolved_locators,
        media_hashes=resolved_media_hashes,
    )


# Explicit aliases for offline runners; neither alias changes the fail-closed gate.
validate_citation = resolve_citation
resolve_citation_access = resolve_citation


__all__ = [
    "CitationResolution",
    "CitationResolver",
    "resolve_citation",
    "resolve_citation_access",
    "validate_citation",
]
