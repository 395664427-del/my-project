"""Deterministic, dimensioned similarity; never a correctness or quality score."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from .contracts import (
    AnswerArtifact,
    Difference,
    Facet,
    PairedAttempt,
    SimilarityFacets,
    SimilarityResult,
    TextSimilarity,
    TimeComparison,
)

RULES_VERSION = "044-similarity@1"
DISCLAIMER = {"zh": "相似不代表正确", "en": "Similarity is not correctness"}
COUNT_FACETS = ("detection_count", "unique_tracklet_count", "candidate_entity_count")
SCALAR_FACETS = ("conclusion", "state", "action_outcome")
ASCII_TOKEN = re.compile(r"[a-z0-9]+")
HAN_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"reason_code": code, "detail_zh": zh, "detail_en": en}


def _refs(answer: AnswerArtifact | None) -> list[str]:
    return [answer.artifact_id] if answer else []


def _facet(
    verdict: str,
    score: float | None,
    our: AnswerArtifact | None,
    external: AnswerArtifact | None,
    reason: dict[str, str] | None = None,
) -> Facet:
    values: dict[str, Any] = {
        "verdict": verdict,
        "score": score,
        "our_refs": _refs(our),
        "external_refs": _refs(external),
    }
    if verdict == "unknown":
        reason = reason or _reason("missing_or_incomparable", "缺失或口径不可比较", "Missing or not comparable")
    if reason:
        values.update(reason)
    return Facet.model_validate(values)


def _scalar_facet(our_value: Any, external_value: Any, our: AnswerArtifact | None, external: AnswerArtifact | None) -> Facet:
    if our_value is None or external_value is None:
        return _facet("unknown", None, our, external)
    if our_value == external_value:
        return _facet("agree", 1.0, our, external)
    return _facet(
        "conflict", 0.0, our, external,
        _reason("value_conflict", "双方结构化取值不同", "Structured values differ"),
    )


def _entity_facet(our_value: Any, external_value: Any, our: AnswerArtifact | None, external: AnswerArtifact | None) -> Facet:
    if our_value is None or external_value is None:
        return _facet("unknown", None, our, external)
    left = {str(item) for item in our_value}
    right = {str(item) for item in external_value}
    union = left | right
    score = len(left & right) / len(union) if union else 1.0
    verdict = "agree" if left == right else "conflict"
    reason = None if verdict == "agree" else _reason("entity_set_conflict", "匿名实体集合不同", "Anonymous entity sets differ")
    return _facet(verdict, score, our, external, reason)


def _count_facet(name: str, our_value: Any, external_value: Any, our: AnswerArtifact | None, external: AnswerArtifact | None) -> Facet:
    if our_value is None or external_value is None:
        return _facet(
            "unknown", None, our, external,
            _reason("count_semantics_unavailable", f"{name} 的双方计数口径不可比较", f"{name} is not available on both sides"),
        )
    if isinstance(our_value, bool) or isinstance(external_value, bool) or not isinstance(our_value, (int, float)) or not isinstance(external_value, (int, float)):
        return _facet("unknown", None, our, external, _reason("invalid_count_type", "计数不是有效数值", "Count is not numeric"))
    return _scalar_facet(our_value, external_value, our, external)


def tokenize(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    tokens = set(ASCII_TOKEN.findall(normalized))
    for run in HAN_RUN.findall(normalized):
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[index:index + 2] for index in range(len(run) - 1))
    return tokens


def lexical_similarity(our_text: str, external_text: str) -> TextSimilarity | None:
    our_tokens = tokenize(our_text)
    external_tokens = tokenize(external_text)
    union = our_tokens | external_tokens
    if not union:
        return None
    return TextSimilarity(
        kind="lexical_similarity_not_semantic",
        score=len(our_tokens & external_tokens) / len(union),
        algorithm="deterministic_token_jaccard_v1",
    )


def _windows(facets: dict[str, Any] | None) -> tuple[list[dict[str, float]], list[dict[str, float]], str | None, bool]:
    if not facets:
        return [], [], None, False
    windows: list[dict[str, float]] = []
    points: list[dict[str, float]] = []
    alignment = facets.get("alignment_ref")
    trusted = True
    for item in facets.get("time_windows") or []:
        try:
            start = float(item["start_s"])
            end = float(item["end_s"])
        except (KeyError, TypeError, ValueError):
            return windows, points, alignment, False
        if end <= start:
            raise ValueError("time windows must be half-open positive intervals [start_s,end_s)")
        windows.append({"start_s": start, "end_s": end})
        item_alignment = item.get("alignment_ref", alignment)
        if alignment is None:
            alignment = item_alignment
        elif item_alignment != alignment:
            trusted = False
        if not item_alignment:
            trusted = False
    for item in facets.get("point_events") or []:
        try:
            point = float(item["point_s"] if isinstance(item, dict) else item)
        except (KeyError, TypeError, ValueError):
            return windows, points, alignment, False
        points.append({"point_s": point})
    if not alignment:
        trusted = False
    if facets.get("source_frame") is not None:
        frame = facets["source_frame"]
        trusted = trusted and frame.get("clock_source") in {"decoded_pts", "packet_pts", "verified_cfr"}
    return windows, points, alignment, trusted


def _duration(window: dict[str, float]) -> float:
    return window["end_s"] - window["start_s"]


def _iou(left: dict[str, float], right: dict[str, float]) -> float:
    intersection = max(0.0, min(left["end_s"], right["end_s"]) - max(left["start_s"], right["start_s"]))
    union = max(left["end_s"], right["end_s"]) - min(left["start_s"], right["start_s"])
    return intersection / union if union > 0 else 0.0


def _match_windows(our: list[dict[str, float]], external: list[dict[str, float]]) -> list[tuple[int, int, float]]:
    candidates = sorted(
        ((_iou(left, right), left_index, right_index)
         for left_index, left in enumerate(our)
         for right_index, right in enumerate(external)),
        key=lambda item: (-item[0], item[1], item[2]),
    )
    used_left: set[int] = set()
    used_right: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for score, left_index, right_index in candidates:
        if left_index in used_left or right_index in used_right:
            continue
        used_left.add(left_index)
        used_right.add(right_index)
        matches.append((left_index, right_index, score))
    return sorted(matches)


def compare_time(our_facets: dict[str, Any] | None, external_facets: dict[str, Any] | None) -> TimeComparison:
    our_windows, our_points, our_alignment, our_trusted = _windows(our_facets)
    external_windows, external_points, external_alignment, external_trusted = _windows(external_facets)
    our_has_time = bool(our_windows or our_points)
    external_has_time = bool(external_windows or external_points)
    if not our_has_time or not external_has_time:
        status = "not_applicable" if not our_has_time and not external_has_time else "missing_one_side"
        return TimeComparison(
            iou=None, center_mae_s=None, boundary_mae_s=None,
            alignment_ref=our_alignment or external_alignment, status=status,
        )
    if our_alignment != external_alignment or not our_trusted or not external_trusted:
        return TimeComparison(
            iou=None, center_mae_s=None, boundary_mae_s=None,
            alignment_ref=our_alignment or external_alignment, status="untrusted_timebase",
        )
    if our_points or external_points:
        if not our_points or not external_points or len(our_points) != len(external_points):
            return TimeComparison(iou=None, center_mae_s=None, boundary_mae_s=None, alignment_ref=our_alignment, status="missing_one_side")
        remaining = list(enumerate(external_points))
        errors: list[float] = []
        for our_point in our_points:
            index, nearest = min(remaining, key=lambda item: (abs(item[1]["point_s"] - our_point["point_s"]), item[0]))
            remaining.remove((index, nearest))
            errors.append(abs(nearest["point_s"] - our_point["point_s"]))
        mae = sum(errors) / len(errors) if errors else None
        return TimeComparison(iou=None, center_mae_s=mae, boundary_mae_s=mae, alignment_ref=our_alignment, status="comparable")
    if not our_windows or not external_windows:
        status = "not_applicable" if not our_windows and not external_windows else "missing_one_side"
        return TimeComparison(iou=None, center_mae_s=None, boundary_mae_s=None, alignment_ref=our_alignment, status=status)
    matches = _match_windows(our_windows, external_windows)
    intersection = sum(
        max(0.0, min(our_windows[left]["end_s"], external_windows[right]["end_s"]) - max(our_windows[left]["start_s"], external_windows[right]["start_s"]))
        for left, right, _ in matches
    )
    union = sum(_duration(window) for window in our_windows) + sum(_duration(window) for window in external_windows) - intersection
    center_errors: list[float] = []
    boundary_errors: list[float] = []
    for left, right, _ in matches:
        our_window = our_windows[left]
        external_window = external_windows[right]
        our_center = (our_window["start_s"] + our_window["end_s"]) / 2
        external_center = (external_window["start_s"] + external_window["end_s"]) / 2
        center_errors.append(abs(our_center - external_center))
        boundary_errors.extend((abs(our_window["start_s"] - external_window["start_s"]), abs(our_window["end_s"] - external_window["end_s"])))
    return TimeComparison(
        iou=intersection / union if union > 0 else None,
        center_mae_s=sum(center_errors) / len(center_errors) if center_errors else None,
        boundary_mae_s=sum(boundary_errors) / len(boundary_errors) if boundary_errors else None,
        alignment_ref=our_alignment,
        status="comparable",
    )


def compare_answers(pair: PairedAttempt) -> SimilarityResult:
    our = pair.our_answer
    external = pair.external_answer
    our_facets = our.structured_facets if our else None
    external_facets = external.structured_facets if external else None
    facets = SimilarityFacets(
        conclusion=_scalar_facet((our_facets or {}).get("conclusion"), (external_facets or {}).get("conclusion"), our, external),
        entities=_entity_facet((our_facets or {}).get("entities"), (external_facets or {}).get("entities"), our, external),
        detection_count=_count_facet("detection_count", (our_facets or {}).get("detection_count"), (external_facets or {}).get("detection_count"), our, external),
        unique_tracklet_count=_count_facet("unique_tracklet_count", (our_facets or {}).get("unique_tracklet_count"), (external_facets or {}).get("unique_tracklet_count"), our, external),
        candidate_entity_count=_count_facet("candidate_entity_count", (our_facets or {}).get("candidate_entity_count"), (external_facets or {}).get("candidate_entity_count"), our, external),
        state=_scalar_facet((our_facets or {}).get("state"), (external_facets or {}).get("state"), our, external),
        action_outcome=_scalar_facet((our_facets or {}).get("action_outcome"), (external_facets or {}).get("action_outcome"), our, external),
    )
    differences: list[Difference] = []
    for name, facet in facets:
        if facet.verdict == "agree":
            continue
        differences.append(Difference(
            kind="count" if name.endswith("count") else ("entity" if name == "entities" else "conclusion"),
            our_refs=facet.our_refs,
            external_refs=facet.external_refs,
            reason_code=facet.reason_code or "missing_or_incomparable",
            detail_zh=facet.detail_zh or "缺失或口径不可比较",
            detail_en=facet.detail_en or "Missing or not comparable",
            needs_adjudication=facet.verdict == "conflict",
        ))
    time_comparison = compare_time(our_facets, external_facets)
    if time_comparison.status == "comparable" and (time_comparison.iou not in {None, 1.0} or (time_comparison.center_mae_s or 0) > 0):
        differences.append(Difference(
            kind="time", our_refs=_refs(our), external_refs=_refs(external),
            reason_code="time_window_conflict", detail_zh="双方时间窗口不一致", detail_en="Time windows differ",
            needs_adjudication=True,
        ))
    elif time_comparison.status in {"missing_one_side", "untrusted_timebase"}:
        differences.append(Difference(
            kind="time", our_refs=_refs(our), external_refs=_refs(external),
            reason_code="time_unavailable", detail_zh="时间缺失或时基不可信", detail_en="Time is missing or its timebase is untrusted",
            needs_adjudication=False,
        ))
    text_similarity = None
    if our and external:
        text_similarity = lexical_similarity(our.text, external.text)
        if text_similarity is None:
            differences.append(Difference(
                kind="unavailable", our_refs=_refs(our), external_refs=_refs(external),
                reason_code="empty_text", detail_zh="至少一方没有可比较词元", detail_en="At least one side has no comparable tokens",
                needs_adjudication=False,
            ))
    else:
        differences.append(Difference(
            kind="run_failure", our_refs=_refs(our), external_refs=_refs(external),
            reason_code="answer_missing", detail_zh="至少一方缺少答案", detail_en="At least one answer is missing",
            needs_adjudication=False,
        ))
    return SimilarityResult(
        schema_version="044-similarity-result@1",
        similarity_id=f"sim_{pair.pair_id}",
        pair_id=pair.pair_id,
        rules_version=RULES_VERSION,
        facets=facets,
        text_similarity=text_similarity,
        time_comparison=time_comparison,
        differences=differences,
        disclaimer=DISCLAIMER,
    )


def compare_attempts(attempts: Iterable[PairedAttempt]) -> list[SimilarityResult]:
    return [compare_answers(attempt) for attempt in attempts]


__all__ = ["compare_answers", "compare_attempts", "compare_time", "lexical_similarity", "tokenize"]
