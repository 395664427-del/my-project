"""Blind, append-only report professionalism and compliance review for 044.

The module is deliberately offline and deterministic. It never infers report quality
from prose, length, model names, or tool counts. Human rubric scores remain separate
from objective hard-failure facts, and source mappings stay sealed until every
required independent review and adjudication is complete.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .contracts import (
    Adjudication,
    AnswerArtifact,
    BlindItem,
    LocalizedReason,
    ReportReviewSet,
    Review,
    ReviewDimensions,
)

RUBRIC_VERSION = "044-report-rubric@1"
REVIEW_DIMENSIONS = (
    "completeness",
    "evidence",
    "clarity",
    "limitations",
    "delivery",
    "bilingual",
    "compliance",
)
_BLIND_VIEW_VERSION = "044-blind-report-view@1"
_REDACTED = "[来源已隐藏 / SOURCE REDACTED]"
_REASON_CODE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_BLIND_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
_SIDE_LABEL = re.compile(r"(?<![a-z0-9])(?:our|external|competitor)(?![a-z0-9])", re.IGNORECASE)

# Findings contain only a category and character span, never the matched source name.
# The metadata rule removes the complete assignment so a redacted value cannot still
# reveal that a model, producer, engine, side, or tool was named.
_STATIC_SOURCE_RULES = (
    (
        "source_metadata",
        r"(?<![A-Za-z0-9_])(?:model|model_profile(?:_id)?|producer|provider|engine|side|"
        r"answer[_ -]?source|report[_ -]?source|tool(?:_name)?|generated[_ -]?by|artifact[_ -]?id|attempt[_ -]?id)"
        r"\s*[:=]\s*(?:\"[^\"\r\n]{1,200}\"|'[^'\r\n]{1,200}'|[^\s,;，；]{1,200})",
    ),
    (
        "model_or_brand",
        r"(?<![A-Za-z0-9_])(?:panoptes|jiuwen|九问百目|video arts|videoarts|"
        r"vlx(?:[-_ ](?:vr|flow|seek))?|"
        r"deepseek(?:[-_ ][a-z0-9.]+)?|openai|chatgpt|gpt[-_ ]?[a-z0-9.]+|"
        r"claude(?:[-_ ]?[a-z0-9.]+)?|gemini(?:[-_ ]?[a-z0-9.]+)?|qwen(?:[-_ ]?[a-z0-9.]+)?|"
        r"glm(?:[-_ ]?[a-z0-9.]+)?|doubao(?:[-_ ]?[a-z0-9.]+)?|yolox(?:[-_ ]?[a-z0-9.]+)?|"
        r"d-fine|bytetrack|embeddinggemma(?:[-_ ]?[a-z0-9.]+)?|siglip(?:[-_ ]?[a-z0-9.]+)?|"
        r"openjiuwen|om-agent|aivideoplatform)(?![A-Za-z0-9_])",
    ),
    (
        "tool_name",
        r"(?<![A-Za-z0-9_])(?:(?:inspect|measure|read|detect|count|probe|get)_[a-z][a-z0-9_]+|"
        r"motion_map|dense_frames|roi_focus|frame_cache|run_events|agent_runtime|eyes_tools|"
        r"source_frame_locator|reactagent|src/panoptes|panoptes\.eval)(?![A-Za-z0-9_])",
    ),
    (
        "source_label",
        r"(?<![A-Za-z0-9_])(?:our\s+(?:system|platform|model|report|answer|team)|"
        r"external\s+(?:system|platform|model|report|answer|provider)|"
        r"competitor\s+(?:system|platform|model|report|answer)|我方|竞品|外部答案|内部答案|内部系统|"
        r"本平台|本系统)(?![A-Za-z0-9_])",
    ),
)

_DIMENSION_LABELS = {
    "completeness": ("完整性", "Completeness"),
    "evidence": ("证据性", "Evidence"),
    "clarity": ("清晰度", "Clarity"),
    "limitations": ("局限性", "Limitations"),
    "delivery": ("交付", "Delivery"),
    "bilingual": ("双语", "Bilingual completeness"),
    "compliance": ("遵从性", "Compliance"),
}


@dataclass(frozen=True)
class PreparedBlindItem:
    """Reviewer-safe view plus a private source seal held by the coordinator."""

    blind_item: BlindItem
    blind_view: str
    review_set_id: str = field(repr=False)
    _source: str = field(repr=False)
    _mapping_sha256: str = field(repr=False)

    @property
    def blind_id(self) -> str:
        return self.blind_item.blind_id

    @property
    def sealed_source_mapping_ref(self) -> str:
        return self.blind_item.sealed_source_mapping_ref


@dataclass(frozen=True)
class ProfessionalismAssessment:
    """A dimensioned quality result, independent from formal review eligibility."""

    passed: bool
    dimension_status: dict[str, str]
    failures: tuple[LocalizedReason, ...]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalized_identifiers(identifiers: Iterable[str]) -> tuple[str, ...]:
    unique: dict[str, str] = {}
    for raw in identifiers:
        if not isinstance(raw, str):
            raise TypeError("source identifiers must be strings")
        value = raw.strip()
        if len(value) < 3:
            raise ValueError("direct source identifiers must contain at least three characters")
        unique.setdefault(value.casefold(), value)
    return tuple(sorted(unique.values(), key=lambda value: (-len(value), value.casefold(), value)))


def _source_pattern(extra_identifiers: Iterable[str] = ()) -> re.Pattern[str]:
    groups = [f"(?P<{name}>{pattern})" for name, pattern in _STATIC_SOURCE_RULES]
    identifiers = _normalized_identifiers(extra_identifiers)
    if identifiers:
        literals = "|".join(re.escape(value) for value in identifiers)
        groups.append(f"(?P<direct_identifier>(?<![A-Za-z0-9_])(?:{literals})(?![A-Za-z0-9_]))")
    return re.compile("|".join(groups), re.IGNORECASE)


def deidentify_text(text: str, *, extra_identifiers: Iterable[str] = ()) -> tuple[str, list[str]]:
    """Return an independently redacted text and non-revealing scan findings."""
    if not isinstance(text, str):
        raise TypeError("report text must be a string")
    pattern = _source_pattern(extra_identifiers)
    findings: list[str] = []

    def redact(match: re.Match[str]) -> str:
        kind = match.lastgroup or "source_identifier"
        findings.append(f"{kind}@chars:{match.start()}-{match.end()}")
        return _REDACTED

    return pattern.sub(redact, text), findings


def scan_source_identifiers(text: str, *, extra_identifiers: Iterable[str] = ()) -> list[str]:
    """Scan model, brand, tool, side-label, metadata, and caller-supplied identifiers."""
    _, findings = deidentify_text(text, extra_identifiers=extra_identifiers)
    return findings


def _mapping_digest(blind_id: str, source: str) -> str:
    payload = json.dumps(
        {"blind_id": blind_id, "source": source},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def prepare_blind_item(
    artifact: AnswerArtifact,
    *,
    review_set_id: str,
    blind_id: str | None = None,
    extra_identifiers: Iterable[str] = (),
) -> PreparedBlindItem:
    """Create a new reviewer view without mutating or rewriting the source artifact.

    Any direct identifier in the original marks deidentification as failed even though
    the reviewer view itself is redacted. This preserves the blinding-failure risk and
    fail-closed formal gate instead of silently laundering a leaked source label.
    """
    if not isinstance(artifact, AnswerArtifact):
        raise TypeError("artifact must be an AnswerArtifact")
    if not review_set_id or not review_set_id.strip():
        raise ValueError("review_set_id is required")
    automatic_identifiers = [
        value for value in (artifact.artifact_id, artifact.attempt_id, artifact.provenance.producer)
        if isinstance(value, str) and len(value.strip()) >= 3
    ]
    identifiers = (*automatic_identifiers, *tuple(extra_identifiers))
    normalized_identifiers = _normalized_identifiers(identifiers)
    if blind_id is None:
        identity = f"{review_set_id}\0{artifact.artifact_id}\0{artifact.content_sha256}"
        blind_id = "blind_" + sha256_text(identity)[:24]
    if not _BLIND_ID.fullmatch(blind_id):
        raise ValueError("blind_id must use only opaque alphanumeric, underscore, dot, or hyphen characters")
    if _SIDE_LABEL.search(blind_id) or scan_source_identifiers(blind_id, extra_identifiers=normalized_identifiers):
        raise ValueError("blind_id must not reveal a source or artifact identity")

    redacted_body, findings = deidentify_text(artifact.text, extra_identifiers=normalized_identifiers)
    blind_view = f"{_BLIND_VIEW_VERSION}\nblind_id: {blind_id}\n\n{redacted_body}"
    residual = scan_source_identifiers(blind_view, extra_identifiers=normalized_identifiers)
    if residual:
        raise ValueError("deidentification incomplete in independent blind view")
    digest = _mapping_digest(blind_id, artifact.side)
    item = BlindItem(
        blind_id=blind_id,
        answer_artifact_sha256=artifact.content_sha256,
        blind_view_sha256=sha256_text(blind_view),
        deidentification_status="failed" if findings else "passed",
        source_identifier_findings=findings,
        sealed_source_mapping_ref=f"sealed://{digest}",
    )
    return PreparedBlindItem(
        blind_item=item,
        blind_view=blind_view,
        review_set_id=review_set_id,
        _source=artifact.side,
        _mapping_sha256=digest,
    )


def create_review_set(
    prepared_items: Iterable[PreparedBlindItem],
    *,
    review_set_id: str,
    rubric_version: str = RUBRIC_VERSION,
) -> ReportReviewSet:
    items = list(prepared_items)
    if not items:
        raise ValueError("at least one prepared blind item is required")
    if any(item.review_set_id != review_set_id for item in items):
        raise ValueError("prepared blind item belongs to a different review_set_id")
    blind_ids = [item.blind_id for item in items]
    if len(set(blind_ids)) != len(blind_ids):
        raise ValueError("duplicate blind_id")
    return ReportReviewSet(
        schema_version="044-report-review@1",
        review_set_id=review_set_id,
        rubric_version=rubric_version,
        blind_items=[item.blind_item for item in items],
        reviews=[],
        adjudications=[],
        source_reveal=None,
        formal_conclusion_allowed=False,
    )


def blind_views(prepared_items: Iterable[PreparedBlindItem]) -> dict[str, str]:
    """Return only reviewer-safe views; sealed source mappings are not included."""
    views = {item.blind_id: item.blind_view for item in prepared_items}
    return views


def validate_dimensions(value: ReviewDimensions | Mapping[str, Any]) -> ReviewDimensions:
    raw = value.model_dump(mode="json") if isinstance(value, ReviewDimensions) else dict(value)
    if set(raw) != set(REVIEW_DIMENSIONS) or len(raw) != len(REVIEW_DIMENSIONS):
        raise ValueError("rubric requires exactly seven review dimensions")
    for name in REVIEW_DIMENSIONS:
        score = raw[name]
        if isinstance(score, bool):
            raise ValueError(f"{name} score cannot be a boolean")
        if type(score) is int and not 1 <= score <= 5:
            raise ValueError(f"{name} score must be between 1 and 5")
        if score is not None and type(score) is not int and score not in {"pass", "fail", "not_run"}:
            raise ValueError(f"{name} score has an invalid rubric value")
    return ReviewDimensions.model_validate(raw)


def _reviewer_key(reviewer_id: str) -> str:
    return reviewer_id.strip().casefold()


def _coerce_review(value: Review | Mapping[str, Any]) -> Review:
    raw = value.model_dump(mode="json") if isinstance(value, Review) else dict(value)
    raw["dimensions"] = validate_dimensions(raw["dimensions"]).model_dump(mode="json")
    return Review.model_validate(raw)


def _coerce_adjudication(value: Adjudication | Mapping[str, Any]) -> Adjudication:
    raw = value.model_dump(mode="json") if isinstance(value, Adjudication) else dict(value)
    raw["dimensions"] = validate_dimensions(raw["dimensions"]).model_dump(mode="json")
    return Adjudication.model_validate(raw)


def _coerce_review_set(value: ReportReviewSet | Mapping[str, Any]) -> ReportReviewSet:
    if isinstance(value, ReportReviewSet):
        return value
    raw = dict(value)
    # Persisted eligibility is only a projection. Recompute it from the actual
    # deidentification, reviewer and adjudication facts instead of trusting it.
    raw["formal_conclusion_allowed"] = False
    for row in raw.get("reviews", []):
        if isinstance(row, Mapping) and "dimensions" in row:
            validate_dimensions(row["dimensions"])
    for row in raw.get("adjudications", []):
        if isinstance(row, Mapping) and "dimensions" in row:
            validate_dimensions(row["dimensions"])
    return ReportReviewSet.model_validate(raw)


def _current_reviews(review_set: ReportReviewSet, blind_id: str | None = None) -> list[Review]:
    superseded = {review_id for review in review_set.reviews for review_id in review.supersedes}
    return [
        review for review in review_set.reviews
        if review.review_id not in superseded and (blind_id is None or review.blind_id == blind_id)
    ]


def current_reviews(review_set: ReportReviewSet | Mapping[str, Any], blind_id: str | None = None) -> list[Review]:
    value = _coerce_review_set(review_set)
    _validate_links(value)
    return list(_current_reviews(value, blind_id))


def _require_bilingual_reason(reason_zh: str, reason_en: str) -> None:
    if not _HAN.search(reason_zh) or not _LATIN.search(reason_en):
        raise ValueError("adjudication reason must be bilingual Chinese and English")


def _validate_links(review_set: ReportReviewSet) -> None:
    blind_ids = [item.blind_id for item in review_set.blind_items]
    if len(set(blind_ids)) != len(blind_ids):
        raise ValueError("duplicate blind_id")
    review_ids = [review.review_id for review in review_set.reviews]
    if len(set(review_ids)) != len(review_ids):
        raise ValueError("duplicate review_id")
    adjudication_ids = [item.adjudication_id for item in review_set.adjudications]
    if len(set(adjudication_ids)) != len(adjudication_ids):
        raise ValueError("duplicate adjudication_id")
    reviews_by_id = {review.review_id: review for review in review_set.reviews}

    for review in review_set.reviews:
        validate_dimensions(review.dimensions)
        if review.blind_id not in blind_ids:
            raise ValueError(f"review references unknown blind_id: {review.blind_id}")
        for old_id in review.supersedes:
            old = reviews_by_id.get(old_id)
            if old is None:
                raise ValueError(f"unknown superseded review reference: {old_id}")
            if old.blind_id != review.blind_id or _reviewer_key(old.reviewer_id) != _reviewer_key(review.reviewer_id):
                raise ValueError("a review revision must supersede the same reviewer and blind item")

    active = _current_reviews(review_set)
    active_reviewer_keys: set[tuple[str, str]] = set()
    for review in active:
        key = (review.blind_id, _reviewer_key(review.reviewer_id))
        if key in active_reviewer_keys:
            raise ValueError("two different reviewers required: one reviewer has multiple active reviews")
        active_reviewer_keys.add(key)

    for adjudication in review_set.adjudications:
        validate_dimensions(adjudication.dimensions)
        _require_bilingual_reason(adjudication.reason_zh, adjudication.reason_en)
        if adjudication.blind_id not in blind_ids:
            raise ValueError(f"adjudication references unknown blind_id: {adjudication.blind_id}")
        referenced: list[Review] = []
        for review_id in adjudication.review_refs:
            review = reviews_by_id.get(review_id)
            if review is None:
                raise ValueError(f"unknown review reference: {review_id}")
            if review.blind_id != adjudication.blind_id:
                raise ValueError("adjudication review reference belongs to another blind item")
            referenced.append(review)
        if len({_reviewer_key(review.reviewer_id) for review in referenced}) < 2:
            raise ValueError("adjudication requires two different reviewers")


def _replace_set(review_set: ReportReviewSet, **changes: Any) -> ReportReviewSet:
    raw = review_set.model_dump(mode="json")
    raw.update(changes)
    return ReportReviewSet.model_validate(raw)


def add_review(review_set: ReportReviewSet | Mapping[str, Any], review: Review | Mapping[str, Any]) -> ReportReviewSet:
    """Append a review or an explicit same-reviewer revision; never overwrite history."""
    current = validate_review_set(review_set)
    if current.source_reveal is not None:
        raise ValueError("source mapping is already revealed; start a new review set")
    candidate = _coerce_review(review)
    if candidate.review_id in {item.review_id for item in current.reviews}:
        raise ValueError("duplicate review_id")
    previous = [
        item for item in _current_reviews(current, candidate.blind_id)
        if _reviewer_key(item.reviewer_id) == _reviewer_key(candidate.reviewer_id)
    ]
    if previous:
        if len(previous) != 1 or list(candidate.supersedes) != [previous[0].review_id]:
            raise ValueError("reviewer already has an active review; a second independent score is not allowed")
    elif candidate.supersedes:
        raise ValueError("a review revision must supersede the same reviewer's active review")
    updated = _replace_set(
        current,
        reviews=[*current.reviews, candidate],
        source_reveal=None,
        formal_conclusion_allowed=False,
    )
    _validate_links(updated)
    return updated


def append_adjudication(
    review_set: ReportReviewSet | Mapping[str, Any],
    adjudication: Adjudication | Mapping[str, Any],
) -> ReportReviewSet:
    """Append adjudication over all current independent reviews, preserving both."""
    current = validate_review_set(review_set)
    if current.source_reveal is not None:
        raise ValueError("source mapping is already revealed; start a new review set")
    candidate = _coerce_adjudication(adjudication)
    if candidate.adjudication_id in {item.adjudication_id for item in current.adjudications}:
        raise ValueError("duplicate adjudication_id")
    if candidate.blind_id not in {item.blind_id for item in current.blind_items}:
        raise ValueError("adjudication references unknown blind_id")
    active = _current_reviews(current, candidate.blind_id)
    if len({_reviewer_key(review.reviewer_id) for review in active}) < 2:
        raise ValueError("two different reviewers are required before adjudication")
    known_ids = {review.review_id for review in current.reviews if review.blind_id == candidate.blind_id}
    unknown = set(candidate.review_refs).difference(known_ids)
    if unknown:
        raise ValueError("unknown review reference: " + ", ".join(sorted(unknown)))
    if set(candidate.review_refs) != {review.review_id for review in active}:
        raise ValueError("adjudication must reference all current independent reviews")
    updated = _replace_set(
        current,
        adjudications=[*current.adjudications, candidate],
        source_reveal=None,
        formal_conclusion_allowed=False,
    )
    _validate_links(updated)
    return updated


def _reason(code: str, blind_id: str, zh: str, en: str) -> LocalizedReason:
    return LocalizedReason(reason_code=code, detail_zh=f"{zh}（{blind_id}）", detail_en=f"{en} ({blind_id})")


def _limitations(review_set: ReportReviewSet, *, include_source_reveal: bool) -> list[LocalizedReason]:
    limitations: list[LocalizedReason] = []
    for item in review_set.blind_items:
        if item.deidentification_status != "passed":
            limitations.append(_reason(
                "deidentification_failed", item.blind_id,
                "去标识失败，不能形成正式结论", "Deidentification failed; no formal conclusion is allowed",
            ))
        elif item.source_identifier_findings:
            limitations.append(_reason(
                "source_identifier_findings_present", item.blind_id,
                "仍有来源标识风险", "Source-identifier findings remain",
            ))
        active = _current_reviews(review_set, item.blind_id)
        reviewer_keys = {_reviewer_key(review.reviewer_id) for review in active}
        if len(reviewer_keys) < 2:
            limitations.append(_reason(
                "two_distinct_reviewers_required", item.blind_id,
                "至少需要两名不同复核员", "At least two distinct reviewers are required",
            ))
            continue
        active_ids = {review.review_id for review in active}
        current_adjudications = [
            adjudication for adjudication in review_set.adjudications
            if adjudication.blind_id == item.blind_id and set(adjudication.review_refs) == active_ids
        ]
        if not current_adjudications:
            limitations.append(_reason(
                "adjudication_required", item.blind_id,
                "当前独立评分尚缺追加裁决", "Current independent reviews still require appended adjudication",
            ))
    if include_source_reveal:
        if review_set.source_reveal is None:
            if not limitations:
                limitations.append(LocalizedReason(
                    reason_code="source_reveal_required",
                    detail_zh="必需裁决完成后才能揭示来源并形成正式结论。",
                    detail_en="Sources must be revealed after all required adjudications before a formal conclusion.",
                ))
        else:
            if limitations:
                limitations.append(LocalizedReason(
                    reason_code="source_reveal_premature",
                    detail_zh="来源在必需双评与裁决完成前被揭示。",
                    detail_en="Sources were revealed before required independent reviews and adjudications completed.",
                ))
            expected_ids = {item.blind_id for item in review_set.blind_items}
            if set(review_set.source_reveal) != expected_ids or any(
                review_set.source_reveal.get(blind_id) not in {"our", "external"} for blind_id in expected_ids
            ):
                limitations.append(LocalizedReason(
                    reason_code="source_reveal_mismatch",
                    detail_zh="揭示映射与密封盲评项不一致。",
                    detail_en="The revealed mapping does not match the sealed blind items.",
                ))
    return limitations


def review_limitations(
    review_set: ReportReviewSet | Mapping[str, Any], *, include_source_reveal: bool = True,
) -> list[LocalizedReason]:
    value = validate_review_set(review_set)
    return _limitations(value, include_source_reveal=include_source_reveal)


def validate_review_set(review_set: ReportReviewSet | Mapping[str, Any]) -> ReportReviewSet:
    """Recompute, never trust, the persisted formal_conclusion_allowed flag."""
    value = _coerce_review_set(review_set)
    _validate_links(value)
    allowed = not _limitations(value, include_source_reveal=True)
    return _replace_set(value, formal_conclusion_allowed=allowed)


def reveal_sources(
    review_set: ReportReviewSet | Mapping[str, Any],
    prepared_items: Iterable[PreparedBlindItem],
) -> ReportReviewSet:
    """Open seals only after all current reviews and adjudications are complete."""
    current = validate_review_set(review_set)
    if current.source_reveal is not None:
        raise ValueError("source mapping is already revealed")
    blocked = _limitations(current, include_source_reveal=False)
    if blocked:
        raise ValueError(
            "source reveal blocked for current independent reviews: "
            + ", ".join(dict.fromkeys(reason.reason_code for reason in blocked))
        )
    prepared = list(prepared_items)
    by_id = {item.blind_id: item for item in prepared}
    if len(by_id) != len(prepared) or set(by_id) != {item.blind_id for item in current.blind_items}:
        raise ValueError("prepared seals do not match the review set")
    reveal: dict[str, str] = {}
    for item in current.blind_items:
        seal = by_id[item.blind_id]
        if seal.review_set_id != current.review_set_id or seal.blind_item != item:
            raise ValueError("prepared blind item does not match the sealed review item")
        expected_digest = _mapping_digest(item.blind_id, seal._source)
        if seal._mapping_sha256 != expected_digest or item.sealed_source_mapping_ref != f"sealed://{expected_digest}":
            raise ValueError("sealed source mapping hash mismatch")
        reveal[item.blind_id] = seal._source
    return _replace_set(current, source_reveal=reveal, formal_conclusion_allowed=True)


def dimension_disagreements(
    left: ReviewDimensions | Mapping[str, Any], right: ReviewDimensions | Mapping[str, Any],
) -> tuple[str, ...]:
    left_value = validate_dimensions(left)
    right_value = validate_dimensions(right)
    return tuple(
        name for name in REVIEW_DIMENSIONS
        if getattr(left_value, name) != getattr(right_value, name)
    )


def _score_status(score: int | str | None) -> str:
    if score == "pass" or (type(score) is int and score >= 4):
        return "pass"
    if score is None or score == "not_run":
        return "not_run"
    return "fail"


def assess_professionalism(
    dimensions: ReviewDimensions | Mapping[str, Any],
    *,
    hard_failures: Mapping[str, Iterable[str]] | None = None,
) -> ProfessionalismAssessment:
    """Apply seven non-compensatory rubric gates and explicit objective failures.

    A passing professionalism assessment requires every dimension to pass. Numeric
    levels 4–5 pass; 1–3 fail. ``not_run``/``None`` remain not run. Objective facts
    such as a missing promised file or sampled-evidence full-video negation override
    even a high human score for that dimension; they never rewrite the human review.
    """
    value = validate_dimensions(dimensions)
    failures_by_dimension: dict[str, tuple[str, ...]] = {name: () for name in REVIEW_DIMENSIONS}
    for name, raw_codes in (hard_failures or {}).items():
        if name not in failures_by_dimension:
            raise ValueError(f"unsupported hard-failure dimension: {name}")
        codes = (raw_codes,) if isinstance(raw_codes, str) else tuple(raw_codes)
        for code in codes:
            if not isinstance(code, str) or not _REASON_CODE.fullmatch(code):
                raise ValueError("hard-failure codes must be stable machine reason codes")
        failures_by_dimension[name] = tuple(dict.fromkeys(codes))

    dimension_status: dict[str, str] = {}
    failures: list[LocalizedReason] = []
    for name in REVIEW_DIMENSIONS:
        codes = failures_by_dimension[name]
        status = "fail" if codes else _score_status(getattr(value, name))
        dimension_status[name] = status
        if status == "pass":
            continue
        label_zh, label_en = _DIMENSION_LABELS[name]
        if codes:
            reason_code = codes[0]
            detail_zh = f"{label_zh}硬门失败：{', '.join(codes)}。"
            detail_en = f"{label_en} hard gate failed: {', '.join(codes)}."
        elif status == "not_run":
            reason_code = f"{name}_not_run"
            detail_zh = f"{label_zh}维度未执行，不能折算为通过。"
            detail_en = f"{label_en} was not run and cannot be counted as a pass."
        else:
            reason_code = f"{name}_failed"
            detail_zh = f"{label_zh}维度未通过，其他维度不能抵销。"
            detail_en = f"{label_en} did not pass; other dimensions cannot compensate."
        failures.append(LocalizedReason(
            reason_code=reason_code,
            detail_zh=detail_zh,
            detail_en=detail_en,
        ))
    return ProfessionalismAssessment(
        passed=all(status == "pass" for status in dimension_status.values()),
        dimension_status=dimension_status,
        failures=tuple(failures),
    )


__all__ = [
    "REVIEW_DIMENSIONS",
    "RUBRIC_VERSION",
    "PreparedBlindItem",
    "ProfessionalismAssessment",
    "add_review",
    "append_adjudication",
    "assess_professionalism",
    "blind_views",
    "create_review_set",
    "current_reviews",
    "deidentify_text",
    "dimension_disagreements",
    "prepare_blind_item",
    "reveal_sources",
    "review_limitations",
    "scan_source_identifiers",
    "sha256_text",
    "validate_dimensions",
    "validate_review_set",
]
