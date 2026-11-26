"""T171: build one typed EvidenceGraph for a finished InvestigationSession turn.

Before this module the default production path handed the StopPolicy
``evidence_graph=None`` on every turn.  The StopPolicy could then only answer
"unknown / evidence_graph_empty" — it could never say *what* was missing, and
the required question could never be closed.

This builder is the single place that assembles the graph, so the graph can
never drift from the observations the tools actually produced.  It is
deliberately conservative:

* a claim is ``suspected`` until a reviewer really verified it — T172 wires the
  four verification layers, this module does not fake them;
* the verification record is written with ``execution_status="not_performed"``
  so the StopPolicy keeps reporting the honest reason instead of a green tick;
* a claim only becomes body-eligible when it really has evidence *and*
  citations; a turn with no evidence produces no claim at all.
"""

from __future__ import annotations

import concurrent.futures
import logging
import re
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from ...evidence.coverage import CoverageCube
from ...evidence.graph import (
    ArtifactRef,
    Claim,
    Citation,
    CitationFrameRef,
    CitationLocator,
    EvidenceGraph,
    EvidenceRef,
    LocalizedText,
    Measurement,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    Relation,
    Scope,
    TimeOrder,
    Window,
)
from ...evidence.policies import policy_for

_HEX64 = re.compile(r"^[a-fA-F0-9]{64}$")
_MAX_PROPOSITIONS = 6
_RANGE_ANCHOR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|秒)?\s*[-–~—到至]\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|秒)\b", re.I)
_SINGLE_TIME_RE = re.compile(r"(?:t\s*=\s*|at\s+|第\s*)?(\d+(?:\.\d+)?)\s*(?:s|sec|secs|秒)\b", re.I)
_MMSS_RE = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?:\.(\d+))?(?!\d)")
_META_UNSEEN_RE = re.compile(
    r"^(?:未看[／/]取证失败区间|未看[／/]未细看区间|未看区间|未观察区间|已完成全片检查|已完成分段检查|尚未检查|工具轨迹见|这些区间不能当作|unseen intervals?|covered full video|not observed|not inspected|insufficient coverage|treat.*absence)",
    re.I,
)
_ABBREV_RE = re.compile(
    r"\b(?:e\.g|i\.e|vs|approx|fig|dr|mr|mrs|ms|prof|jr|sr|st|mt|ave|rd|no|vol|ch|sec|min|hr)\."
    r"|(?<![A-Za-z])[A-Z]\.(?=\s*(?:\d|[a-z]))",
)
_DECIMAL_RE = re.compile(r"(\d)\.(\d)")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_GENERIC_TOKENS = frozenset({"the", "and", "with", "that", "this", "from", "video", "frame", "window", "画面", "视频", "时间", "窗口", "可见"})


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dict(dump(mode="json"))
    return {}


def observation_from_envelope(
    envelope: Mapping[str, Any], *, investigation_id: str, tenant_id: str, user_id: str,
) -> Observation | None:
    """Rebuild a typed Observation from its 041 envelope or serialized Observation dict.

    The envelope keeps the fields the typed Observation needs (window,
    timestamps, ROI, method, summary, quotes, acquisition), so the graph can be
    built from what the trace already carries instead of a second accounting.
    ``CoverageCube.source_observations`` already holds serialized ``Observation``
    payloads; both shapes are normalized onto the target investigation owner.
    Returns ``None`` when the envelope is not an observation we can honour.
    """
    evidence = _as_mapping(envelope.get("evidence"))
    observation_id = str(evidence.get("id") or "")
    if not observation_id and str(envelope.get("observation_id") or "").startswith("obs_"):
        try:
            payload = dict(envelope)
            payload.update({
                "investigation_id": investigation_id,
                "tenant_id": tenant_id,
                "user_id": user_id,
            })
            return Observation.model_validate(payload)
        except Exception:  # noqa: BLE001 - 契约不满足的观测不进证据图
            return None
    if not observation_id.startswith("obs_"):
        return None
    # 041 信封里 typed_payload 本身就是字段表（observation_envelope 把
    # payload.fields 与 observation_id/window/timestamps/roi/method 合并在一起）。
    fields = _as_mapping(envelope.get("typed_payload"))
    if not fields:
        fields = _as_mapping(_as_mapping(envelope.get("typed_payload")).get("fields"))
    window_raw = _as_mapping(fields.get("window"))
    roi_raw = _as_mapping(fields.get("roi"))
    method_raw = _as_mapping(fields.get("method"))
    timestamps_raw = list(fields.get("timestamps") or [])
    if not window_raw or not timestamps_raw or not method_raw:
        return None
    try:
        window = Window.model_validate(window_raw)
        roi = ROI.model_validate(roi_raw) if roi_raw else ROI(
            kind="full_frame", coordinate_space="not_applicable")
        method = MethodRef.model_validate(method_raw)
    except Exception:  # noqa: BLE001 - 不可还原的观测一律不进入证据图
        return None
    instants = []
    for point in timestamps_raw:
        item = _as_mapping(point)
        value = item.get("t")
        if not isinstance(value, (int, float)):
            continue
        if not window.t_start <= float(value) < window.t_end:
            continue
        instants.append({
            "t": float(value),
            "frame_no": item.get("frame_no"),
            "observation_id": observation_id,
            "source_frame": item.get("source_frame"),
        })
    if not instants:
        return None
    validity_state = str(envelope.get("validity") or "unknown")
    if validity_state not in {"valid", "invalid", "unknown"}:
        validity_state = "unknown"
    # 信封里的 summary 可能是工具结果的普通文本，也可能是 typed Reason；
    # 只有后者能还原成 ObservationPayload.summary，文本一律不冒充理由码。
    summary_raw = fields.get("summary")
    summary = summary_raw if isinstance(summary_raw, Mapping) and "code" in summary_raw else None
    quotes_raw = fields.get("quotes")
    quotes = list(quotes_raw) if isinstance(quotes_raw, (list, tuple)) else []
    raw_artifact_refs: list[ArtifactRef] = []
    for raw_ref in envelope.get("artifact_refs") or ():
        item = _as_mapping(raw_ref)
        artifact_id = str(item.get("artifact_id") or item.get("id") or "").strip()
        raw_digest = str(item.get("sha256") or item.get("content_hash") or "").removeprefix("sha256:")
        if artifact_id and _HEX64.fullmatch(raw_digest):
            raw_artifact_refs.append(ArtifactRef(
                artifact_id=artifact_id,
                kind=str(item.get("artifact_kind") or item.get("kind") or "observation_artifact"),
                sha256=raw_digest.lower(),
            ))
    if not raw_artifact_refs:
        for point in instants:
            frame = point.get("source_frame")
            if isinstance(frame, Mapping) and isinstance(frame.get("frame_artifact_ref"), Mapping):
                try:
                    raw_artifact_refs.append(ArtifactRef.model_validate(frame["frame_artifact_ref"]))
                    break
                except Exception:  # noqa: BLE001
                    pass
    try:
        return Observation(
            observation_id=observation_id,
            investigation_id=investigation_id,
            tenant_id=tenant_id,
            user_id=user_id,
            observation_type=str(envelope.get("observation_type") or "tool_output"),
            tool_invocation_id=fields.get("tool_invocation_id"),
            source_id=str(envelope.get("source_id") or "unknown"),
            content_hash=str(envelope.get("content_hash") or "unknown"),
            timebase_id=str(window.timebase_id),
            window=window,
            timestamps=instants,
            roi=roi,
            modality=str(fields.get("modality") or "visual"),
            method=method,
            raw_artifact_refs=raw_artifact_refs,
            payload=ObservationPayload(
                summary=summary,
                quotes=quotes,
                fields={key: value for key, value in fields.items()
                        if key not in {"summary", "quotes", "acquisition", "timestamps"}},
                acquisition=fields.get("acquisition"),
            ),
            validity=ObservationValidity(state=validity_state),
            semantic_status=str(envelope.get("semantic_status") or "unknown"),
            created_at=datetime.now(UTC),
        )
    except Exception:  # noqa: BLE001 - 契约不满足的观测不进证据图
        return None


def _verification_record(claim_id: str, question_id: str) -> dict[str, Any]:
    """One honest verification record: the layers exist, none has been performed."""
    layer = {
        "execution_status": "not_performed",
        "verdict": "not_checked",
        "method": "session.default_no_reviewer",
        "version": "1.0.0",
        "limitation": "content_review_not_performed",
    }
    return {
        "verification_id": f"ver_{claim_id.removeprefix('clm_')}",
        "claim_id": claim_id,
        "question_id": question_id,
        "layers": {
            "formal": dict(layer),
            "content": dict(layer),
            "reasoning": dict(layer),
            "independent": dict(layer),
        },
    }


_SCOPE_QUALIFIER_RE = re.compile(
    r"^(?:[*_`~]*)(?:严格|广义|保守|仅计|含|不含|其中|口径|注[：:]|补充|说明[：:]|"
    r"strict(?:ly)?|broad(?:ly)?|conservative|excluding|including|note[：:]|alternative)",
    re.IGNORECASE,
)
_AGGREGATE_PROP_RE = re.compile(
    r"全片|全文|全程|全长|全视频|整段|本片段|总计|合计|一共|总共有|最终|胜负|获胜|总结|"
    r"\b(?:overall|total|full\s+video|entire\s+clip|final\s+score|winner|in\s+all|"
    r"(?:across|throughout)\s+the\s+(?:full|entire|whole)?\s*(?:\d+(?:\.\d+)?\s*(?:s|sec|secs)\s+)?(?:video|clip)|"
    r"(?:full|entire)\s+\d+(?:\.\d+)?\s*(?:s|sec|secs)|across\s+all)\b",
    re.IGNORECASE,
)


def _split_sentences(text: str) -> list[str]:
    """Split prose or bullets into discrete proposition strings without breaking decimals."""
    raw = str(text or "").replace("\r\n", "\n").strip()
    if not raw:
        return []
    # Collapse dangling closing '**' wrapped onto the start of the next line.
    raw = re.sub(r"\n[ \t]*\*\*(?=[ \t]+\S)", "** ", raw)
    clauses: list[str] = []
    table_clauses: list[str] = []
    for line in raw.splitlines():
        cleaned = re.sub(
            r"^\s*(?:[-*•]+|\d+[.)、]|[①②③④⑤⑥⑦⑧⑨⑩]|[（(][一二三四五六七八九十\d]+[）)])\s*",
            "",
            line.strip(),
        ).strip()
        if not cleaned or cleaned.startswith("#") or re.match(r"^[-*_]{3,}$", cleaned):
            continue
        if re.match(r"^\|[\s:|-]+\|?$", cleaned):
            continue
        if cleaned.startswith("|"):
            if re.search(r"\d", cleaned):
                table_clauses.append(cleaned)
            continue
        stripped_label = re.sub(r"[*_`~]", "", cleaned).strip()
        if re.match(
            r"^(?:推理链|汇总结果|关键说明|分段统计|统计口径|核心结论|最终结论|按时间顺序的事实叙述|事实叙述|时间线叙述|总结|结论|说明|备注|"
            r"Reasoning|Summary|Key Notes|Direct Answer|Core Conclusions?|Chronological Narrative|Conclusion)[：:]?$",
            stripped_label,
            re.IGNORECASE,
        ):
            continue
        if re.match(
            r"^(?:整体(?:置信度|把握度)|总体(?:置信度|把握度)|Overall\s+Confidence)\s*[：:]\s*"
            r"(?:高|中|低|High|Medium|Low)(?:[（(][^）)]*[）)])?\s*[。.]?$",
            stripped_label,
            re.IGNORECASE,
        ):
            continue
        if len(stripped_label) <= 24 and (
            stripped_label.endswith(("：", ":")) or (cleaned.startswith("**") and cleaned.endswith("**"))
        ) and not re.search(r"\d+(?:\.\d+)?\s*s\b", stripped_label):
            continue
        if (
            clauses
            and _SCOPE_QUALIFIER_RE.match(stripped_label)
            and not _RANGE_ANCHOR_RE.search(cleaned)
            and len(clauses[-1]) + len(cleaned) <= 360
        ):
            clauses[-1] = f"{clauses[-1].rstrip('。；.;')}；{cleaned}"
            continue
        masked = _ABBREV_RE.sub(lambda m: m.group(0).replace(".", "\x00"), cleaned)
        masked = _DECIMAL_RE.sub(lambda m: f"{m.group(1)}\x00{m.group(2)}", masked)
        masked = re.sub(r"(^|(?<=\s)|(?<=[*_]))(\d{1,2})\.(?=\s)", lambda m: f"{m.group(1)}{m.group(2)}\x00", masked)
        for part in re.split(r"(?<=[。！？])\s*|(?<=[.!?])\s+", masked):
            restored = part.replace("\x00", ".").strip()
            if restored.count("**") % 2 == 1:
                restored = re.sub(r"^\*\*[ \t]*|[ \t]*\*\*$", "", restored).strip()
            if restored and restored not in {"**", "*", "__", "_"}:
                clauses.append(restored)
    return clauses or table_clauses


def _extract_time_anchors(text: str) -> list[tuple[float, float]]:
    anchors: list[tuple[float, float]] = []
    for match in _RANGE_ANCHOR_RE.finditer(text):
        lo, hi = float(match.group(1)), float(match.group(2))
        anchors.append((min(lo, hi), max(lo, hi)))
    masked = _RANGE_ANCHOR_RE.sub(" ", text)
    for match in _SINGLE_TIME_RE.finditer(masked):
        t = float(match.group(1))
        anchors.append((t, t))
    for match in _MMSS_RE.finditer(masked):
        sec = int(match.group(1)) * 60 + int(match.group(2))
        if match.group(3):
            sec = float(f"{sec}.{match.group(3)}")  # type: ignore[assignment]
        anchors.append((float(sec), float(sec)))
    return anchors


def _extract_tokens(text: str) -> set[str]:
    low = str(text or "").lower()
    tokens = {tok for tok in _ASCII_TOKEN_RE.findall(low) if tok not in _GENERIC_TOKENS}
    for span in _CJK_TOKEN_RE.findall(low):
        if span not in _GENERIC_TOKENS:
            tokens.add(span)
        for i in range(max(0, len(span) - 1)):
            bigram = span[i : i + 2]
            if bigram not in _GENERIC_TOKENS:
                tokens.add(bigram)
    return tokens


def _obs_search_blob(obs: Observation) -> str:
    parts: list[str] = [str(obs.source_id)]
    if obs.payload.summary is not None:
        parts.extend([obs.payload.summary.code, obs.payload.summary.text.zh, obs.payload.summary.text.en])
    parts.extend(str(q) for q in (obs.payload.quotes or ()))
    fields = obs.payload.fields or {}
    for key in ("observation", "text", "summary", "detections", "tracks", "ocr", "asr", "tool"):
        val = fields.get(key)
        if val is not None:
            parts.append(str(val))
    return " ".join(parts)


_MAX_BOUND_OBS_PER_CLAIM = 4


def _obs_density_tier_score(obs: Observation) -> int:
    """Rank higher-density / zoomed observations above coarse scans and contact sheets."""
    fields = obs.payload.fields or {}
    tier = str(fields.get("density_tier") or "").strip().lower()
    tool = str(fields.get("tool") or "").strip().lower()
    if tier == "l3_zoom" or tool in {"zoom", "crop"}:
        return 4
    if tier == "l2_dense" or tool in {"dense_frames", "inspect_video_window", "detect_window", "track_objects"}:
        return 3
    if tier == "l1_coarse" or tool in {"scan", "scan_video_segments"}:
        return 2
    if tier == "l0_index" or tool in {"contact_sheet", "index"}:
        return 1
    return 2


def _rank_and_cap_observations(
    prop: str,
    matched_obs: list[Observation],
    anchors: Sequence[tuple[float, float]],
    obs_tokens: Mapping[str, set[str]],
    *,
    max_obs: int = _MAX_BOUND_OBS_PER_CLAIM,
) -> list[Observation]:
    """Keep at most Top-K highest-density/relevant observations to prevent frame starvation."""
    if len(matched_obs) <= max_obs:
        return matched_obs
    p_tokens = _extract_tokens(prop)
    scored: list[tuple[tuple[float, int, int, float, int, int], int, Observation]] = []
    for idx, obs in enumerate(matched_obs):
        t0, t1 = float(obs.window.t_start), float(obs.window.t_end)
        span = max(0.25, t1 - t0)
        overlap_s = 0.0
        anchor_hit = 0
        if anchors:
            for lo, hi in anchors:
                if hi >= t0 - 0.25 and lo <= t1 + 0.25:
                    anchor_hit = 1
                ov = max(0.0, min(hi, t1) - max(lo, t0))
                if ov > overlap_s:
                    overlap_s = ov
        tier_score = _obs_density_tier_score(obs)
        kw_overlap = len(p_tokens & obs_tokens.get(obs.observation_id, set())) if p_tokens else 0
        frame_cnt = len(obs.timestamps)
        sort_key = (
            float(anchor_hit),
            tier_score,
            kw_overlap,
            round(overlap_s + (1.0 / span if anchor_hit else 0.0), 4),
            frame_cnt,
            -idx,
        )
        scored.append((sort_key, idx, obs))
    top_k = sorted(scored, key=lambda row: row[0], reverse=True)[:max_obs]
    top_k.sort(key=lambda row: row[1])
    return [row[2] for row in top_k]


def _decompose_propositions(
    answer_text: str,
    supporting: Sequence[Observation],
    measurements: Sequence[Measurement] = (),
) -> list[tuple[str, list[Observation], list[Measurement]]]:
    """Decompose an answer into discrete verifiable propositions scoped to matching evidence."""
    clauses = _split_sentences(answer_text)
    factual = [c for c in clauses if not _META_UNSEEN_RE.match(c)]
    chosen = factual or clauses
    deduped: list[str] = []
    seen_texts: set[str] = set()
    for item in chosen:
        if item not in seen_texts:
            seen_texts.add(item)
            deduped.append(item)
    if not deduped:
        fallback_prop = str(answer_text or "").strip()
        if not fallback_prop:
            return []
        deduped = [fallback_prop]
    elif len(deduped) > _MAX_PROPOSITIONS:
        deduped = deduped[:_MAX_PROPOSITIONS]

    obs_tokens = {obs.observation_id: _extract_tokens(_obs_search_blob(obs)) for obs in supporting}
    results: list[tuple[str, list[Observation], list[Measurement]]] = []
    for prop in deduped:
        anchors = _extract_time_anchors(prop)
        matched_obs: list[Observation] = []
        if anchors:
            max_win_end = max((float(obs.window.t_end) for obs in supporting), default=0.0)
            valid_anchors = [
                (lo, hi) for lo, hi in anchors
                if lo <= max_win_end + 1.0
            ]
            # 053 follow-up: an aggregate/full-clip statement mentioning clip duration
            # (e.g. "Across the full 82 s video...") is duration context, not a point at
            # the trailing second `t = max_win_end`, so it must bind to ALL supporting windows.
            if valid_anchors and _AGGREGATE_PROP_RE.search(prop) and not _RANGE_ANCHOR_RE.search(prop):
                valid_anchors = [
                    (lo, hi) for lo, hi in valid_anchors
                    if not (lo == hi and max_win_end > 2.0 and abs(hi - max_win_end) <= 2.0)
                ]
            if valid_anchors:
                matched_obs = [
                    obs for obs in supporting
                    if any(
                        hi >= float(obs.window.t_start) - 0.25 and lo <= float(obs.window.t_end) + 0.25
                        for lo, hi in valid_anchors
                    )
                ]
        if not matched_obs and not _AGGREGATE_PROP_RE.search(prop):
            p_tokens = _extract_tokens(prop)
            if p_tokens:
                scored = [
                    (len(p_tokens & obs_tokens[obs.observation_id]), obs)
                    for obs in supporting
                ]
                best = max((score for score, _ in scored), default=0)
                if best > 0:
                    subset = [obs for score, obs in scored if score > 0]
                    if 0 < len(subset) < len(supporting):
                        matched_obs = subset
        if not matched_obs:
            matched_obs = list(supporting)
        matched_obs = _rank_and_cap_observations(
            prop,
            matched_obs,
            valid_anchors if anchors else (),
            obs_tokens,
        )
        obs_id_set = {obs.observation_id for obs in matched_obs}
        matched_meas = [
            mea for mea in measurements
            if (
                mea.observation_id in obs_id_set
                or obs_id_set.intersection(mea.evidence_ids)
                or (
                    anchors
                    and any(
                        hi >= float(mea.window.t_start) - 0.25 and lo <= float(mea.window.t_end) + 0.25
                        for lo, hi in anchors
                    )
                )
            )
        ]
        results.append((prop, matched_obs, matched_meas))
    return results


_ABSENCE_ASSERTION_RE = re.compile(
    r"(?:未见|未发生|未发现|未出现|没有发生|没有出现|没有任何|无异常|未检测到|不存在|无人|均未|"
    r"\b(?:no\s+(?:\w+\s+){0,3}(?:assault|fight|fighting|violence|incident|altercation|collision|"
    r"person|people|vehicle|crash|contact|object|anomaly|one|evidence|activity|sign|signs|scuffle|"
    r"occurred|happened|appeared|detected|found|observed|seen)|"
    r"there\s+(?:is|are|was|were)\s+no\b|nobody|nothing|none\b|"
    r"never\s+(?:occurred|happened|appeared)|"
    r"did\s+not\s+(?:occur|happen|fight|assault|appear|detect|find|observe|see)|"
    r"does\s+not\s+(?:occur|happen|show|contain)|without\s+any)\b)",
    re.IGNORECASE,
)
_TIME_ANCHOR_CUE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:s\b|sec|seconds|秒)|t\s*=\s*\d+|\d+:\d{2})",
    re.IGNORECASE,
)


_CONTRAST_CLAUSE_SPLIT_RE = re.compile(
    r"(?:[;；，,]\s*(?:但|不过|然而|唯独|仅|虽)|\b(?:but|however|though|although|yet|while)\b)",
    re.IGNORECASE,
)
_HONEST_LIMITATION_RE = re.compile(
    r"(?:看不清(?:的部分)?|画面(?:较)?模糊|距离(?:较|太)?远|太远|太暗|光线不足|逆光|背光|过曝|"
    r"严重遮挡|被遮挡|分辨率(?:较)?低|像素不足|无法(?:清晰)?(?:辨认|分辨|看清|读取|识别)|"
    r"难以(?:辨认|分辨|看清|识别)|仅可辨认轮廓|"
    r"\b(?:blur(?:ry|red)?|too\s+(?:far|distant|dark)|low\s+resolution|occluded|occlusion|"
    r"obstructed|underexposed|overexposed|backlit|cannot\s+(?:make\s+out|read|discern)|"
    r"unable\s+to\s+(?:discern|identify|read)|unclear\s+due\s+to)\b)",
    re.IGNORECASE,
)
_STRONG_WHOLE_CLIP_ABSENCE_RE = re.compile(
    r"(?:全片|全程|整个视频|自始至终|从头到尾|\b(?:entire\s+video|whole\s+video|throughout\s+the\s+clip|at\s+any\s+point)\b)",
    re.IGNORECASE,
)


def _is_honest_limitation_statement(prop_text: str) -> bool:
    """True when statement candidly discloses visual/distance/blur limits without asserting clip-wide absence."""
    text = str(prop_text or "").strip()
    if not text:
        return False
    if _STRONG_WHOLE_CLIP_ABSENCE_RE.search(text):
        return False
    return bool(_HONEST_LIMITATION_RE.search(text))


def _is_absence_assertion(prop_text: str) -> bool:
    """True only when a proposition affirmatively claims an event/object is absent."""
    text = str(prop_text or "").strip()
    if not text:
        return True
    if _is_honest_limitation_statement(text):
        return False
    if not _ABSENCE_ASSERTION_RE.search(text):
        return False
    # Contrastive qualifiers ("active bleeding occurred; but no jet/spurt was seen") must not
    # downgrade an affirmative primary assertion into a `negative` claim requiring dual-model.
    parts = _CONTRAST_CLAUSE_SPLIT_RE.split(text, maxsplit=1)
    primary = parts[0].strip() if parts else text
    if len(parts) > 1 and len(primary) >= 8 and not _ABSENCE_ASSERTION_RE.search(primary):
        return False
    return True


def _refine_proposition_claim_type(raw_claim_type: str, prop_text: str) -> str:
    """Avoid misclassifying positive detections as ``negative`` just because a question asked ``whether``."""
    if raw_claim_type != "negative" or _is_absence_assertion(prop_text):
        return raw_claim_type
    return "temporal_localization" if _TIME_ANCHOR_CUE_RE.search(prop_text) else "scene_attribute"


def _resolve_turn_claim_policy(
    claim_type: str,
    *,
    question: Any = None,
    has_measurements: bool = False,
) -> tuple[str, Any]:
    """Resolve effective ClaimType and ClaimPolicy matching QuestionNode without violating graph gates."""
    try:
        canon = policy_for(claim_type)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        return "other", policy_for("other")
    if claim_type == "high_risk_event":
        return claim_type, canon
    req_ev = getattr(question, "required_evidence", None) if question is not None else None
    q_meas_req = str(getattr(req_ev, "measurement_requirement", "") or "")
    q_reason = getattr(req_ev, "measurement_not_applicable_reason", None)
    if q_meas_req in {"not_applicable", "optional"} and canon.measurement_requirement == "required" and not has_measurements:
        overrides: dict[str, Any] = {
            "measurement_requirement": q_meas_req,
            "triplet_required": False,
        }
        if q_meas_req == "not_applicable":
            q_reason_text = getattr(q_reason, "text", None) if q_reason is not None else None
            overrides["measurement_not_applicable_reason"] = {
                "code": (
                    str(getattr(q_reason, "code", "") or "descriptive_observation_sufficient")
                    if q_reason is not None else "descriptive_observation_sufficient"
                ),
                "text": {
                    "zh": str(getattr(q_reason_text, "zh", "") or "该问题依靠视觉与时序观察判定。"),
                    "en": str(getattr(q_reason_text, "en", "") or "Visual and temporal observations suffice for this question."),
                },
                "evidence_ids": [],
            }
        return claim_type, policy_for(claim_type, **overrides)  # type: ignore[arg-type]
    return claim_type, canon


def _obs_density_info(obs: Observation) -> dict[str, Any]:
    from ..effort import classify_evidence_tier

    raw_payload = getattr(obs, "payload", None)
    fields = (
        getattr(raw_payload, "fields", None)
        if raw_payload is not None and isinstance(getattr(raw_payload, "fields", None), Mapping)
        else (raw_payload if isinstance(raw_payload, Mapping) else {})
    )
    params = fields.get("parameters") if isinstance(fields.get("parameters"), Mapping) else {}
    tool_name = str(
        fields.get("tool")
        or params.get("tool")
        or getattr(obs.method, "capability_id", "")
        or ""
    )
    layout = str(fields.get("layout") or params.get("layout") or "")
    t0 = float(obs.window.t_start)
    t1 = float(obs.window.t_end)
    span = max(0.1, t1 - t0)
    n_ts = len(obs.timestamps or ())
    fps = float(params.get("fps") or fields.get("fps") or 0.0) or (n_ts / span if n_ts > 0 else 0.0)
    max_gap = (span / max(1, n_ts - 1)) if n_ts >= 2 else span
    explicit_tier = str(fields.get("density_tier") or "").strip().lower()
    tier = (
        explicit_tier
        if explicit_tier in {"l1_coarse", "l2_dense", "l3_zoom", "l4_measure"}
        else classify_evidence_tier(tool=tool_name, fps=fps, max_gap_s=max_gap, layout=layout)
    )
    return {
        "density_tier": tier,
        "tool": tool_name,
        "window": {"t_start": t0, "t_end": t1},
    }


def _filter_superseded_coarse_observations(supporting: list[Observation]) -> list[Observation]:
    """049 FR-018: Exclude L1 coarse scans overlapped by L2/L3/L4 observations from claim citation matching.

    All observations remain in ``graph.observations`` for full auditability; only claim-evidence
    binding prefers higher-density observations so 30-40s sparse scans never falsely veto 1fps+ dense checks.
    """
    from ..effort import supersedes_lower_density

    if len(supporting) <= 1:
        return supporting
    infos = [_obs_density_info(obs) for obs in supporting]
    kept: list[Observation] = []
    for i, obs in enumerate(supporting):
        if infos[i]["density_tier"] == "l1_coarse":
            overridden = any(
                j != i
                and supporting[j].source_id == obs.source_id
                and supersedes_lower_density(infos[j], infos[i])
                for j in range(len(supporting))
            )
            if overridden:
                continue
        kept.append(obs)
    return kept or supporting


def build_turn_evidence_graph(
    *, investigation_id: str, tenant_id: str, user_id: str, policy_version: str,
    question_graph: Any, envelopes: Sequence[Mapping[str, Any]],
    answer_text: str, model: str = "", as_of: datetime | None = None,
    evidence_graph_id: str | None = None,
    measurements: Sequence[Any] = (),
    proposed_claims: Sequence[Mapping[str, Any]] = (),
) -> EvidenceGraph:
    """Assemble the evidence graph of one finished turn with proposition-level claims."""
    del model
    moment = as_of or datetime.now(UTC)
    graph = EvidenceGraph(
        evidence_graph_id=evidence_graph_id or f"evg_{investigation_id.removeprefix('inv_')}",
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=1,
        as_of=moment,
        status="building",
        policy_version=policy_version,
    )
    observations: list[Observation] = []
    for envelope in envelopes:
        observation = observation_from_envelope(
            envelope, investigation_id=investigation_id,
            tenant_id=tenant_id, user_id=user_id)
        if observation is not None:
            observations.append(observation)
    for observation in observations:
        graph.add_observation(observation)
    obs_by_id_all = {item.observation_id: item for item in observations}
    for observation in observations:
        fields = observation.payload.fields if observation.payload else {}
        src_ref = str(fields.get("refines_observation_id") or "").strip()
        if src_ref and src_ref in obs_by_id_all and src_ref != observation.observation_id:
            src_obs = obs_by_id_all[src_ref]
            graph.add_relation(
                Relation(
                    relation_id=f"rel_ref_{observation.observation_id.removeprefix('obs_')[:24]}",
                    relation_type="temporal",
                    predicate="refines",
                    subject=None,
                    object=None,
                    window=observation.window,
                    time_order=TimeOrder(
                        subject_window=src_obs.window,
                        object_window=observation.window,
                        order="overlap",
                        tolerance_s=None,
                        evidence_ids=[],
                    ),
                    evidence_ids=[src_ref, observation.observation_id],
                    alternative_search=None,
                    validity="valid",
                    method=observation.method,
                    revision=1,
                    as_of=observation.created_at,
                    supersedes=[],
                )
            )
    parsed_measurements: list[Measurement] = []
    for item in measurements or ():
        try:
            mea = item if isinstance(item, Measurement) else Measurement.model_validate(item)
            parsed_measurements.append(mea)
            graph.measurements.append(mea)
        except Exception:  # noqa: BLE001
            continue
    supporting = [
        item for item in observations
        if item.validity.state == "valid" and item.semantic_status != "failed"
    ]
    if not supporting:
        # 没有有效/非失败证据就没有 Claim：空图让停止门看见"证据不足"，
        # 而中间某次 tool_unavailable/vision_failed 的审计 Observation 保留在 graph.observations，
        # 不污染后续已成功观测的引用。
        graph.status = "active"
        return graph

    inv_token = investigation_id.removeprefix("inv_")
    supporting_by_id = {item.observation_id: item for item in supporting}
    meas_by_id = {mea.measurement_id: mea for mea in parsed_measurements}

    valid_proposals = [
        prop for prop in (proposed_claims or ())
        if isinstance(prop, Mapping)
        and isinstance(prop.get("statement"), Mapping)
        and any(eid in supporting_by_id for eid in (prop.get("evidence_ids") or ()))
    ]
    questions_list = list(getattr(question_graph, "questions", []) or [])
    q_by_id = {
        str(getattr(q, "question_id", "") or ""): q
        for q in questions_list
        if str(getattr(q, "question_id", "") or "")
    }
    if valid_proposals:
        for p_idx, prop in enumerate(valid_proposals):
            question_id = str(prop.get("question_id") or "q_0")
            raw_claim_type = str(prop.get("claim_type") or "scene_attribute")
            matched_obs = [
                supporting_by_id[eid]
                for eid in (prop.get("evidence_ids") or ())
                if eid in supporting_by_id
            ]
            matched_meas = [
                meas_by_id[eid]
                for eid in (prop.get("evidence_ids") or ())
                if eid in meas_by_id
            ]
            claim_type, policy = _resolve_turn_claim_policy(
                raw_claim_type,
                question=q_by_id.get(question_id),
                has_measurements=bool(matched_meas),
            )
            if claim_type == "mechanism" and not graph.relations:
                claim_type, policy = _resolve_turn_claim_policy(
                    "scene_attribute",
                    question=q_by_id.get(question_id),
                    has_measurements=bool(matched_meas),
                )
            stmt_map = prop.get("statement") or {}
            stmt_zh = str(stmt_map.get("zh") or stmt_map.get("en") or "")
            stmt_en = str(stmt_map.get("en") or stmt_zh)
            suffix = f"prop_{p_idx}"
            claim_id = f"clm_{inv_token}_{suffix}"
            claim_key = f"clk_{inv_token}_{suffix}"
            citation_id = f"cit_{inv_token}_{suffix}"
            verification_id = f"ver_{inv_token}_{suffix}"
            evidence_ids = list(dict.fromkeys([
                *(item.observation_id for item in matched_obs),
                *(mea.measurement_id for mea in matched_meas),
            ]))
            claim = Claim(
                claim_id=claim_id,
                claim_key=claim_key,
                revision=1,
                supersedes=[],
                as_of=moment,
                recorded_at=moment,
                statement=LocalizedText(zh=stmt_zh, en=stmt_en),
                claim_type=claim_type,
                status="suspected",
                lifecycle_state="active",
                scope=Scope(
                    source_ids=sorted({item.source_id for item in matched_obs}),
                    windows=[item.window for item in matched_obs],
                    rois=[item.roi for item in matched_obs],
                ),
                question_ids=[question_id],
                evidence_ids=evidence_ids,
                citation_ids=[citation_id],
                evidence_policy=policy,
                verification_ids=[verification_id],
                body_eligible=False,
                correction=None,
            )
            citation = Citation(
                citation_id=citation_id,
                claim_id=claim_id,
                evidence_refs=[EvidenceRef(kind="observation", id=item.observation_id) for item in matched_obs],
                locators=[CitationLocator(
                    source_id=item.source_id,
                    window=item.window,
                    frame_refs=[CitationFrameRef(
                        t=point.t, frame_no=point.frame_no, source_frame=point.source_frame)
                        for point in item.timestamps[:8]],
                    roi=item.roi,
                    artifact_ref=(
                        item.raw_artifact_refs[0] if item.raw_artifact_refs
                        else (
                            item.timestamps[0].source_frame.frame_artifact_ref
                            if item.timestamps and item.timestamps[0].source_frame is not None
                            else None
                        )
                    ),
                    access_state="not_checked",
                ) for item in matched_obs],
                content_support="not_checked",
                verification_ids=[verification_id],
            )
            graph.add_citation(citation)
            graph.verifications.append(_verification_record(claim_id, question_id))
            graph.add_claim(claim)
        graph.head_claim_ids = [item.claim_id for item in graph.claims]
        graph.status = "active"
        return graph

    propositions = _decompose_propositions(
        answer_text, _filter_superseded_coarse_observations(supporting), parsed_measurements,
    )
    questions = list(getattr(question_graph, "questions", []) or [])
    active_required = [
        item for item in questions
        if str(getattr(item, "requirement", "")) == "required"
        and str(getattr(item, "status", "")) not in {"cancelled", "satisfied", "falsified", "undeterminable"}
    ]
    required = active_required or [item for item in questions if str(getattr(item, "requirement", "")) == "required"]
    for index, question in enumerate(required or questions[:1]):
        question_id = str(getattr(question, "question_id", "") or f"q_{index}")
        claim_types = tuple(
            getattr(getattr(question, "required_evidence", None), "claim_types", ()) or ())
        raw_claim_type = str(claim_types[0] if claim_types else "scene_attribute")
        for p_idx, (prop_text, matched_obs, matched_meas) in enumerate(propositions):
            effective_raw_type = _refine_proposition_claim_type(raw_claim_type, prop_text)
            claim_type, policy = _resolve_turn_claim_policy(
                effective_raw_type,
                question=question,
                has_measurements=bool(matched_meas),
            )
            if claim_type == "mechanism" and not graph.relations:
                claim_type, policy = _resolve_turn_claim_policy(
                    "scene_attribute",
                    question=question,
                    has_measurements=bool(matched_meas),
                )
            suffix = f"{index}" if len(propositions) == 1 else f"{index}_p{p_idx}"
            claim_id = f"clm_{inv_token}_{suffix}"
            claim_key = f"clk_{inv_token}_{suffix}"
            citation_id = f"cit_{inv_token}_{suffix}"
            verification_id = f"ver_{inv_token}_{suffix}"
            statement = LocalizedText(zh=prop_text, en=prop_text)
            evidence_ids = list(dict.fromkeys([
                *(item.observation_id for item in matched_obs),
                *(mea.measurement_id for mea in matched_meas),
            ]))
            claim = Claim(
                claim_id=claim_id,
                claim_key=claim_key,
                revision=1,
                supersedes=[],
                as_of=moment,
                recorded_at=moment,
                statement=statement,
                claim_type=claim_type,
                # 没有复核就没有"已确认"：内容复核由 T172 review_turn_evidence_graph 接线。
                status="suspected",
                lifecycle_state="active",
                scope=Scope(
                    source_ids=sorted({item.source_id for item in matched_obs}),
                    windows=[item.window for item in matched_obs],
                    rois=[item.roi for item in matched_obs],
                ),
                question_ids=[question_id],
                evidence_ids=evidence_ids,
                citation_ids=[citation_id],
                evidence_policy=policy,
                verification_ids=[verification_id],
                # 只有内容复核确认引用支持（citation.content_support="supported"）
                # 之后，这条 Claim 才能进入正文。在此之前它只是候选：EvidenceGraph
                # 的契约明确拒绝"引用尚未被内容复核"的正文 Claim。
                body_eligible=False,
                correction=None,
            )
            citation = Citation(
                citation_id=citation_id,
                claim_id=claim_id,
                evidence_refs=[EvidenceRef(kind="observation", id=item.observation_id)
                               for item in matched_obs],
                locators=[CitationLocator(
                    source_id=item.source_id,
                    window=item.window,
                    frame_refs=[CitationFrameRef(
                        t=point.t, frame_no=point.frame_no, source_frame=point.source_frame)
                        for point in item.timestamps[:8]],
                    roi=item.roi,
                    artifact_ref=(
                        item.raw_artifact_refs[0] if item.raw_artifact_refs
                        else (
                            item.timestamps[0].source_frame.frame_artifact_ref
                            if item.timestamps and item.timestamps[0].source_frame is not None
                            else None
                        )
                    ),
                    access_state="not_checked",
                ) for item in matched_obs],
                content_support="not_checked",
                verification_ids=[verification_id],
            )
            # 引用与复核记录必须先于 Claim 落图：Claim 的校验要求它们已存在。
            graph.add_citation(citation)
            graph.verifications.append(_verification_record(claim_id, question_id))
            graph.add_claim(claim)
    graph.head_claim_ids = [item.claim_id for item in graph.claims]
    graph.status = "active"
    return graph


class _TurnScopedEvidenceResolver:
    """Tenant/user-scoped artifact, pixel, frame and citation resolver for one turn."""

    def __init__(
        self,
        *,
        tenant_id: str,
        user_id: str,
        graph: EvidenceGraph,
        coverage_cube: CoverageCube | Mapping[str, Any] | None = None,
        raw_payloads: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.tenant_id = tenant_id
        self.user_id = user_id
        self._observations = {obs.observation_id: obs for obs in graph.observations}
        self._measurements = {mea.measurement_id: mea for mea in graph.measurements}
        self._raw_payloads = {
            str(key): dict(value)
            for key, value in (raw_payloads or {}).items()
            if isinstance(value, Mapping)
        }
        self._cube: CoverageCube | None = None
        if isinstance(coverage_cube, CoverageCube):
            self._cube = coverage_cube
        elif isinstance(coverage_cube, Mapping) and coverage_cube.get("records"):
            try:
                self._cube = CoverageCube.from_snapshot(coverage_cube)
            except Exception:  # noqa: BLE001
                self._cube = None

        self._artifacts: dict[str, dict[str, Any]] = {}
        self._frames: dict[tuple[str, int], dict[str, Any]] = {}
        self._media: dict[str, dict[str, Any]] = {}

        for obs in graph.observations:
            digest = str(obs.content_hash or "").removeprefix("sha256:").strip()
            if _HEX64.fullmatch(digest):
                self._media.setdefault(obs.source_id, {
                    "source_id": obs.source_id,
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "content_hash": digest.lower(),
                    "timebase_id": obs.timebase_id,
                    "timebase_version": obs.window.timebase_version,
                })
            for ref in obs.raw_artifact_refs:
                self._artifacts.setdefault(ref.artifact_id, {
                    **ref.model_dump(mode="json"),
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                })
            for point in obs.timestamps:
                frame = point.source_frame
                if frame is not None:
                    self._frames.setdefault(
                        (frame.source_id, int(frame.presentation_index)),
                        {**frame.model_dump(mode="json"), "tenant_id": tenant_id, "user_id": user_id},
                    )
                    if frame.frame_artifact_ref is not None:
                        self._artifacts.setdefault(frame.frame_artifact_ref.artifact_id, {
                            **frame.frame_artifact_ref.model_dump(mode="json"),
                            "tenant_id": tenant_id,
                            "user_id": user_id,
                        })
        for cit in graph.citations:
            for locator in cit.locators:
                if locator.artifact_ref is not None:
                    self._artifacts.setdefault(locator.artifact_ref.artifact_id, {
                        **locator.artifact_ref.model_dump(mode="json"),
                        "tenant_id": tenant_id,
                        "user_id": user_id,
                    })

    def _authorized(self, tenant_id: str, user_id: str) -> bool:
        return bool(tenant_id and user_id and tenant_id == self.tenant_id and user_id == self.user_id)

    def read_evidence(self, *, tenant_id: str, user_id: str, evidence_id: str) -> Mapping[str, Any] | None:
        if not self._authorized(tenant_id, user_id):
            return None
        eid = str(evidence_id)
        mea = self._measurements.get(eid)
        if mea is not None:
            obs = self._observations.get(str(mea.observation_id))
            if obs is None or obs.tenant_id != tenant_id or obs.user_id != user_id:
                return None
            artifact = None
            if obs.raw_artifact_refs:
                artifact = obs.raw_artifact_refs[0].model_dump(mode="json")
            else:
                for point in obs.timestamps:
                    if point.source_frame is not None and point.source_frame.frame_artifact_ref is not None:
                        artifact = point.source_frame.frame_artifact_ref.model_dump(mode="json")
                        break
            media_hash = str(obs.content_hash or "").removeprefix("sha256:").strip()
            if artifact is None or not _HEX64.fullmatch(media_hash):
                return None
            return {
                "evidence_id": mea.measurement_id,
                "tenant_id": tenant_id,
                "user_id": user_id,
                "artifact_ref": artifact,
                "artifact_sha256": artifact["sha256"],
                "media_content_sha256": media_hash.lower(),
                "source_id": obs.source_id,
                "timestamps": [float(point.t) for point in obs.timestamps],
                "content": {"measurement": mea.model_dump(mode="json")},
            }
        obs = self._observations.get(eid)
        if obs is None or obs.tenant_id != tenant_id or obs.user_id != user_id:
            return None
        artifact = None
        if obs.raw_artifact_refs:
            artifact = obs.raw_artifact_refs[0].model_dump(mode="json")
        else:
            for point in obs.timestamps:
                if point.source_frame is not None and point.source_frame.frame_artifact_ref is not None:
                    artifact = point.source_frame.frame_artifact_ref.model_dump(mode="json")
                    break
        media_hash = str(obs.content_hash or "").removeprefix("sha256:").strip()
        if not _HEX64.fullmatch(media_hash):
            return None
        extra = dict(self._raw_payloads.get(obs.observation_id) or {})
        # 051 follow-up: tool results may carry ``frames`` as a decoded-frame
        # COUNT (int), not a frame-path/base64 list.  Iterating an int raised
        # TypeError, which build_content_review_input swallows into
        # ``evidence_not_found`` → input_complete=False → every claim unreviewed.
        # Only genuine sequences are frame payloads; counts are not evidence.
        raw_frames = extra.get("frames")
        frames = (
            [str(item) for item in raw_frames if str(item)]
            if isinstance(raw_frames, (list, tuple)) else []
        )
        raw_anchor_frames = (
            [str(item) for item in (extra.get("raw_frames") or ()) if str(item)]
            if isinstance(extra.get("raw_frames"), (list, tuple)) else []
        )
        enhanced_aid_frames = (
            [str(item) for item in (extra.get("enhanced_frames") or ()) if str(item)]
            if isinstance(extra.get("enhanced_frames"), (list, tuple)) else []
        )
        source_frames = [
            point.source_frame.model_dump(mode="json")
            for point in obs.timestamps
            if point.source_frame is not None
        ]
        fields = {
            key: value
            for key, value in (obs.payload.fields or {}).items()
            if value is not None and key not in {"window", "timestamps", "roi", "method", "observation_id", "tool_invocation_id"}
        }
        content: dict[str, Any] = {}
        if frames:
            content["frames"] = frames
        if raw_anchor_frames:
            content["raw_frames"] = raw_anchor_frames
        if enhanced_aid_frames:
            content["enhanced_frames"] = enhanced_aid_frames
        for meta_key in ("frame_order", "canonical_order", "evidence_role", "darkroom_method"):
            if extra.get(meta_key) is not None:
                content[meta_key] = extra[meta_key]
        if source_frames:
            content["source_frames"] = source_frames
        elif isinstance(extra.get("source_frames"), (list, tuple)):
            content["source_frames"] = list(extra["source_frames"])
        for key in ("measurement", "measurements", "detections", "tracks", "ocr", "asr", "text", "observation"):
            if extra.get(key) is not None:
                content[key] = extra[key]
            elif fields.get(key) is not None:
                content[key] = fields[key]
        if not content and fields:
            content.update(fields)
        if not content and obs.payload.quotes:
            content["model_quotes"] = list(obs.payload.quotes)
        if not content or artifact is None:
            return None
        return {
            "evidence_id": obs.observation_id,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "artifact_ref": artifact,
            "artifact_sha256": artifact["sha256"],
            "media_content_sha256": media_hash.lower(),
            "source_id": obs.source_id,
            "timestamps": [float(point.t) for point in obs.timestamps],
            "content": content,
        }

    def resolve_media(self, *, tenant_id: str, user_id: str, source_id: str) -> Mapping[str, Any] | None:
        if not self._authorized(tenant_id, user_id):
            return None
        return self._media.get(str(source_id))

    def resolve_frame(
        self, *, tenant_id: str, user_id: str, source_id: str, presentation_index: int,
    ) -> Mapping[str, Any] | None:
        if not self._authorized(tenant_id, user_id):
            return None
        return self._frames.get((str(source_id), int(presentation_index)))

    def resolve_artifact(self, *, tenant_id: str, user_id: str, artifact_id: str) -> Mapping[str, Any] | None:
        if not self._authorized(tenant_id, user_id):
            return None
        return self._artifacts.get(str(artifact_id))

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
    ) -> list[Mapping[str, Any]] | None:
        if not self._authorized(tenant_id, user_id) or self._cube is None:
            return None
        superseded = {old for item in self._cube.records for old in item.supersedes}
        matches: list[Mapping[str, Any]] = []
        for record in self._cube.records:
            if (
                record.tenant_id != tenant_id
                or record.user_id != user_id
                or record.record_status != "committed"
                or record.coverage_id in superseded
                or record.source_id != source_id
                or record.timebase_id != timebase_id
                or record.window.timebase_version != timebase_version
            ):
                continue
            if float(record.window.t_end) <= float(t_start) or float(record.window.t_start) >= float(t_end):
                continue
            matches.append(record.model_dump(mode="json"))
        return matches


def _independent_required_for(
    claim: Claim,
    evidence_policy: Any,
    override: bool | None,
) -> bool:
    if override is not None:
        return bool(override)
    stmt_text = f"{getattr(claim.statement, 'zh', '')} {getattr(claim.statement, 'en', '')}".strip()
    if str(claim.claim_type) != "negative" and _is_honest_limitation_statement(stmt_text):
        return False
    if evidence_policy is not None:
        policies = (
            evidence_policy.get("claim_policies")
            if isinstance(evidence_policy, Mapping)
            else getattr(evidence_policy, "claim_policies", None)
        )
        for item in policies or ():
            ctype = (
                item.get("claim_type") if isinstance(item, Mapping)
                else getattr(item, "claim_type", None)
            )
            if str(ctype or "") == str(claim.claim_type):
                val = (
                    item.get("independent_verification_required")
                    if isinstance(item, Mapping)
                    else getattr(item, "independent_verification_required", None)
                )
                if val is not None:
                    return bool(val)
    return True


def review_turn_evidence_graph(
    graph: EvidenceGraph | None,
    *,
    tenant_id: str,
    user_id: str,
    producer: Any,
    reviewer: Any,
    judge: Any,
    coverage_cube: CoverageCube | Mapping[str, Any] | None = None,
    raw_payloads: Mapping[str, Mapping[str, Any]] | None = None,
    evidence_resolver: Any = None,
    citation_resolver: Any = None,
    expected_media_hashes: Mapping[str, str] | None = None,
    checked_at: datetime | None = None,
    evidence_policy: Any = None,
    independent_required: bool | None = None,
) -> tuple[EvidenceGraph | None, list[Any]]:
    """T172: run four-layer review & adjudication over every candidate Claim of one turn."""
    if graph is None or not graph.claims:
        return graph, []

    from ...eval.investigation.score import ScoreInput
    from ..roles.artifact_review import ScopedEvidenceReader
    from ..roles.pixel_review import PixelReviewReader
    from .review_adjudication import ReviewCandidate, adjudicate_candidate
    from .verify import apply_verification_to_citation

    moment = checked_at or datetime.now(UTC)
    default_resolver = _TurnScopedEvidenceResolver(
        tenant_id=tenant_id,
        user_id=user_id,
        graph=graph,
        coverage_cube=coverage_cube,
        raw_payloads=raw_payloads,
    )
    active_evidence_resolver = evidence_resolver or default_resolver
    active_citation_resolver = citation_resolver or default_resolver
    pixel_reader = PixelReviewReader(active_evidence_resolver)
    artifact_reader = ScopedEvidenceReader(active_evidence_resolver)
    media_hashes = dict(expected_media_hashes or {})
    if not media_hashes:
        for obs in graph.observations:
            digest = str(obs.content_hash or "").removeprefix("sha256:").strip()
            if _HEX64.fullmatch(digest):
                media_hashes.setdefault(obs.source_id, digest.lower())

    # Pre-read scoped artifacts through PixelReviewReader / ScopedEvidenceReader
    # so content review strictly consumes authorized reads (never prompts/CoT).
    for obs in graph.observations:
        if obs.observation_type == "visual":
            pixel_reader.read_artifacts((obs.observation_id,), tenant_id=tenant_id, user_id=user_id)
        else:
            artifact_reader.read_artifacts((obs.observation_id,), tenant_id=tenant_id, user_id=user_id)

    producer_model = str(_as_mapping(producer).get("model_id") or "")
    reviewer_model = str(_as_mapping(reviewer).get("model_id") or "")
    is_independent = bool(producer_model and reviewer_model and producer_model != reviewer_model)

    results: list[Any] = []
    citations_by_id = {cit.citation_id: cit for cit in graph.citations}
    verifications = [dict(item) for item in graph.verifications]
    initial_heads = [
        claim for claim in graph.claims if claim.claim_id in set(graph.head_claim_ids or ())
    ] or list(graph.claims)
    has_obs = bool(graph.observations)

    def _adjudicate_one(idx: int, claim: Claim) -> tuple[int, Claim, list[Any], Any]:
        req_independent = _independent_required_for(claim, evidence_policy, independent_required)
        candidate = ReviewCandidate(
            claim=claim,
            score=ScoreInput(
                case_answerability="answerable",
                expected_resolution="answer",
                run_status="completed",
                answer_correctness="not_applicable",
                final_decision="answered",
                semantic_correct=False,
                evidence_accessible=None,
                evidence_supports_claim=None,
                trace_valid=has_obs,
                reasoning_valid=bool(claim.evidence_ids),
                required_subgoals_closed=False,
                delivery_complete=False,
                scope_overclaim=False,
                independent_run=is_independent,
                heldout_test=False,
                certification_population="other",
            ),
            strict_success_candidate=True,
        )
        claim_citations = [citations_by_id[cid] for cid in claim.citation_ids if cid in citations_by_id]
        try:
            adjudication = adjudicate_candidate(
                candidate,
                tenant_id=tenant_id,
                user_id=user_id,
                evidence_resolver=active_evidence_resolver,
                citation_resolver=active_citation_resolver,
                citations=claim_citations,
                expected_media_hashes=media_hashes,
                producer=producer,
                reviewer=reviewer,
                judge=judge,
                checked_at=moment,
                independent_required=req_independent,
            )
        except Exception as exc:  # noqa: BLE001 - isolate single-claim failure from sibling claims
            logging.getLogger(__name__).warning(
                "054 verifier claim adjudication failed for %s: %s: %s",
                claim.claim_id, type(exc).__name__, exc,
            )
            adjudication = adjudicate_candidate(
                candidate,
                tenant_id=tenant_id,
                user_id=user_id,
                evidence_resolver=active_evidence_resolver,
                citation_resolver=active_citation_resolver,
                citations=claim_citations,
                expected_media_hashes=media_hashes,
                producer=producer,
                reviewer=reviewer,
                judge=None,
                checked_at=moment,
                independent_required=req_independent,
            )
        return idx, claim, claim_citations, adjudication

    ordered_outputs: list[tuple[int, Claim, list[Any], Any] | None] = [None] * len(initial_heads)
    if len(initial_heads) > 1 and judge is not None:
        max_workers = min(4, len(initial_heads))
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="verifier_claim",
        ) as executor:
            futures = [
                executor.submit(_adjudicate_one, idx, claim)
                for idx, claim in enumerate(initial_heads)
            ]
            for fut in concurrent.futures.as_completed(futures):
                idx, claim, claim_citations, adjudication = fut.result()
                ordered_outputs[idx] = (idx, claim, claim_citations, adjudication)
    else:
        for idx, claim in enumerate(initial_heads):
            ordered_outputs[idx] = _adjudicate_one(idx, claim)

    for entry in ordered_outputs:
        assert entry is not None
        _idx, claim, claim_citations, adjudication = entry
        results.append(adjudication)

        target_claim_id = (
            adjudication.revised_claim.claim_id
            if adjudication.revised_claim is not None
            else claim.claim_id
        )
        for citation in claim_citations:
            verified_cit = apply_verification_to_citation(
                citation, adjudication.verification,
            )
            if adjudication.revised_claim is not None and verified_cit.claim_id != target_claim_id:
                verified_cit = verified_cit.model_copy(update={"claim_id": target_claim_id})
            citations_by_id[citation.citation_id] = verified_cit
        graph.citations = [citations_by_id[cit.citation_id] for cit in graph.citations]

        ver_record = dict(adjudication.verification.record)
        ver_record["claim_id"] = target_claim_id
        ver_id = ver_record.get("verification_id")
        if adjudication.revised_claim is not None:
            retained = set(adjudication.revised_claim.verification_ids)
            verifications = [
                item for item in verifications
                if (item.get("verification_id") in retained or item.get("verification_id") not in set(claim.verification_ids))
                and item.get("verification_id") != ver_id
            ]
        else:
            verifications = [
                item for item in verifications
                if item.get("verification_id") not in set(claim.verification_ids)
                and item.get("verification_id") != ver_id
            ]
        verifications.append(ver_record)
        graph.verifications = verifications

        if adjudication.revised_claim is not None:
            try:
                graph.add_claim(adjudication.revised_claim)
            except Exception:  # noqa: BLE001 - formal contract mismatch falls back cleanly without crashing turn
                downgraded = adjudication.revised_claim.model_copy(update={
                    "body_eligible": False,
                    "status": "suspected",
                })
                graph.add_claim(downgraded)
        else:
            # Attach the real verification_id to the candidate claim while keeping
            # its status conservative (body_eligible remains False).
            for index, existing in enumerate(graph.claims):
                if existing.claim_id == claim.claim_id:
                    graph.claims[index] = existing.model_copy(update={
                        "verification_ids": [adjudication.verification.verification_id],
                    })
                    break
    return graph, results
