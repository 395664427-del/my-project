"""Video Agent Loop 单一控制面（T-20261110-02）。

本模块回答两个问题，且**只在这里回答**：

1. **这一轮该不该进同一套视频取证循环？**
   有视频、单视频、问题不是纯检索/元数据/显式报告时，默认进 `agent_loop`；
   A0/A1 只保留给「没有视频」或「纯检索」。判定是纯函数，理由码可审计
   （`should_use_agent_loop`），不再按题型挑引擎。
2. **这一轮能看多少次？**
   `for_video()` 用「视频时长比例 × 用户档位」算取证预算，并给出下限——
   下限必须够扫一遍全片 `motion_map` 再加若干次 `scan`，而不是写死 3 次。

覆盖图（`working_set`）也在这里维护：每次工具调用把窗口写进六分区账本
（复用 `loop.coverage`），下一轮提示词只拿 map + 目标，不重复上一轮像素。

边界：本模块不碰 DB、网络、模型；只做判定与区间账本，便于单测与回放。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from . import coverage as coverage_mod

#: 每 60 秒视频给多少次取证调用（标准档）。42.58s 路口约 5 次。
DEFAULT_CALLS_PER_MINUTE = 6.0
#: 下限：1 次全片 motion_map + 至少 3 次 scan/dense/zoom。
DEFAULT_CALLS_FLOOR = 4
#: 上限：一次对话的取证调用硬顶（载荷/成本，不是产品判断）。
DEFAULT_CALLS_CAP = 24
#: 用户档位倍率。fast=快问快答，standard=默认，thorough=用户显式要彻底。
TIER_MULTIPLIER = {"fast": 0.6, "standard": 1.0, "thorough": 1.6}

#: 纯检索意图（不重新看画面）。只有这些意图允许在「有视频」时仍走 A1。
RETRIEVAL_INTENTS = frozenset({"search"})

#: 这些意图本来就要求产物/多视频/边界说明，不能被默认循环吃掉。
NON_LOOP_INTENTS = frozenset({"compare", "act", "unsupported", "report"})


def _int_setting(settings: Any, name: str, default: int, *, minimum: int = 1) -> int:
    try:
        value = int(getattr(settings, name, default) or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _float_setting(settings: Any, name: str, default: float, *, minimum: float = 0.0) -> float:
    try:
        value = float(getattr(settings, name, default) or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def clamp_tier(tier: str | None) -> str:
    """把任意档位名收口到三档之一；未知值按 standard（不静默当无限）。"""
    value = str(tier or "").strip().lower()
    return value if value in TIER_MULTIPLIER else "standard"


def tier_for_context(context: Mapping[str, Any] | None, *,
                     requested_mode: str = "", budget_tier: str = "") -> str:
    """用户档位 → 取证档位。

    显式 `budget_tier` > 显式推理模式 > 默认 standard。只影响预算，不影响引擎。
    """
    ctx = dict(context or {})
    explicit = str(ctx.get("budget_tier") or budget_tier or "").strip().lower()
    if explicit:
        return clamp_tier(explicit)
    mode = str(ctx.get("reasoning") or requested_mode or "").strip().lower()
    if mode in ("deep", "thorough"):
        return "thorough"
    if mode in ("off", "analysis", "fast"):
        return "fast"
    return "standard"


@dataclass(frozen=True)
class EvidenceBudget:
    """一次对话的取证预算（调用次数 + 帧数）。纯值对象，可序列化。"""

    duration_s: float
    tier: str
    calls: int
    frames_per_call: int
    frames: int
    floor_calls: int
    per_minute: float
    cap: int
    raw_calls: float = 0.0
    source: str = "duration_ratio+tier"

    @property
    def scans_after_map(self) -> int:
        """扣掉一次全片 motion_map 后还能做几次视觉取证。"""
        return max(0, int(self.calls) - 1)

    @property
    def motion_map_covered(self) -> bool:
        """预算下限是否保证能扫完全片 motion_map。"""
        return int(self.calls) >= 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "duration_s": round(float(self.duration_s), 3),
            "tier": self.tier,
            "calls": int(self.calls),
            "frames_per_call": int(self.frames_per_call),
            "frames": int(self.frames),
            "floor_calls": int(self.floor_calls),
            "per_minute": float(self.per_minute),
            "cap": int(self.cap),
            "raw_calls": round(float(self.raw_calls), 3),
            "scans_after_map": self.scans_after_map,
            "motion_map_covered": self.motion_map_covered,
            "source": self.source,
        }

    def describe(self, lang: str = "zh") -> str:
        if str(lang).lower() == "en":
            return (f"evidence budget {self.calls} calls / {self.frames} frames "
                    f"({self.tier}, {self.duration_s:.1f}s video; "
                    f"1 whole-video motion_map + up to {self.scans_after_map} visual passes)")
        return (f"取证预算 {self.calls} 次 / {self.frames} 帧（{self.tier} 档，"
                f"视频 {self.duration_s:.1f}s；1 次全片 motion_map + 最多 "
                f"{self.scans_after_map} 次视觉取证）")


def for_video(duration_s: float, *, tier: str = "standard",
              settings: Any = None) -> EvidenceBudget:
    """按「时长比例 × 档位」算预算，并保证下限能扫全片 + 若干次精看。"""
    try:
        duration = max(0.0, float(duration_s or 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    name = clamp_tier(tier)
    per_minute = _float_setting(settings, "agent_evidence_calls_per_minute",
                                DEFAULT_CALLS_PER_MINUTE, minimum=0.1)
    floor_calls = _int_setting(settings, "agent_evidence_calls_floor",
                               DEFAULT_CALLS_FLOOR)
    cap = _int_setting(settings, "agent_evidence_calls_cap", DEFAULT_CALLS_CAP)
    # 配置错误（cap < floor）时以下限为准，但不超过 cap 的语义仍要显式：
    # 这里选择「下限优先」，因为扫不完全片正是本卡要消灭的失败。
    cap = max(cap, floor_calls)
    per_call = _int_setting(settings, "agent_evidence_frames",
                            12)
    raw = (duration / 60.0) * per_minute * TIER_MULTIPLIER[name]
    calls = int(min(cap, max(floor_calls, math.ceil(raw - 1e-9))))
    frames = calls * max(1, per_call)
    frame_cap = _int_setting(settings, "agent_evidence_frames_max", 48)
    frames = max(1, min(frames, calls * max(1, frame_cap)))
    return EvidenceBudget(
        duration_s=round(duration, 3), tier=name, calls=calls,
        frames_per_call=max(1, per_call), frames=frames,
        floor_calls=floor_calls, per_minute=per_minute, cap=cap,
        raw_calls=raw,
    )


#: 旧选择器 → 是否允许进同一条循环（A2/A4 进；A0/A1/A3 留在原路径）。
#: v3 起这只是兼容输入，不是运行时档位。
_LADDER_LOOP: dict[str, bool] = {"A0": False, "A1": False, "A2": True,
                                 "A3": False, "A4": True}
#: 旧 A4 要求多视频；单视频的 A4 不是合法组合，按显式档位留在原路径。
_LADDER_NEEDS_MULTI: dict[str, bool] = {"A4": True}


def should_use_agent_loop(
    *, intent: str, query: str, video_ids: list[str], requested_ladder: str = "",
    general_question: bool = False, metadata_question: bool = False,
    explicit_report: bool = False, context: Mapping[str, Any] | None = None,
    settings: Any = None, observe_available: bool = True,
    open_question: bool = False,
) -> tuple[bool, str]:
    """这一轮是否进同一条视频循环。返回 `(是否, 理由码)`，纯函数。

    单视频返回 `agent_loop` / `agent_explore`；多视频返回 `multi_video_for_each`
    （同一循环的外层 for-each + 三态合并，不是第二套引擎）。允许留在 A0/A1/A3
    的条件仍是：无视频 / 纯检索 / 元数据或平台能力问题 / 用户显式档位 /
    显式要报告产物；多视频的 compare/开放问法不再被挡在 A4 计划外。
    """
    if not bool(getattr(settings, "agent_loop_enabled", True)):
        return False, "agent_loop_disabled"
    if not observe_available:
        return False, "observe_unavailable"
    ids = [str(v) for v in (video_ids or []) if str(v)]
    if not ids:
        return False, "no_single_video"
    multi = len(ids) > 1
    ladder = str(requested_ladder or "").strip().upper()
    # 旧选择器只作为“要不要走循环”的兼容输入；用映射表判定，不做档位分支。
    if ladder and not _LADDER_LOOP.get(ladder, True):
        return False, "explicit_ladder"
    if _LADDER_NEEDS_MULTI.get(ladder, False) and not multi:
        return False, "explicit_ladder"
    if intent in RETRIEVAL_INTENTS:
        return False, "pure_retrieval"
    if intent in NON_LOOP_INTENTS and not (multi and intent == "compare"):
        return False, f"intent_{intent}"
    if general_question or metadata_question:
        return False, "no_frames_needed"
    if explicit_report:
        return False, "explicit_report"
    ctx = dict(context or {})
    if str(ctx.get("reasoning") or "").lower() == "off" and not bool(
            getattr(settings, "agent_loop_respect_fast_mode", False)):
        # 显式「视频分析」仍走同一循环，只是用 fast 预算；这里保留开关，
        # 让需要严格单轮输出的部署可以关掉（默认不关）。
        pass
    if multi:
        return True, "multi_video_for_each"
    return True, ("agent_explore" if open_question else "agent_loop")


# ---------------------------------------------------------------------------
# 覆盖图 / working set
# ---------------------------------------------------------------------------

#: 工具 → 六分区。motion_map 是零 token 的免费信号，只算 indexed，不算「看过」。
_TOOL_LANES = {
    "motion_map": "indexed",
    "scan": "sampled",
    # inspect_video_window 是取证包装器：未指明内部工具时按真实抽样保守计 sampled，
    # 不再静默丢弃窗口（此前导致多视频子勘查 evidence 为空 → 库层拒收 → 整轮 500）。
    "inspect_video_window": "sampled",
    "dense_frames": "inspected",
    "zoom": "inspected",
    "posture": "sampled",
    "detect_window": "sampled",
    "refer_window": "sampled",
    "reid_compare": "sampled",
    "count_instances": "sampled",
    "read_frame_text": "inspected",
    "measure_gap_window": "measured",
    "interact_attribute": "measured",
    "segment_mask": "measured",
}


def empty_coverage(duration_s: float) -> dict[str, Any]:
    return coverage_mod.empty(duration_s)


def note_coverage(cov: dict[str, Any], *, tool: str, start_s: float, end_s: float,
                  frames: int = 0, fps: float = 0.0) -> dict[str, Any]:
    """把一次工具调用并入覆盖图。未知工具不写（不虚报覆盖）。"""
    lane = _TOOL_LANES.get(str(tool or ""))
    if lane is None:
        return cov
    duration = float(cov.get("duration_s") or 0.0)
    t0 = max(0.0, float(start_s or 0.0))
    t1 = min(duration, float(end_s or 0.0)) if duration > 0 else float(end_s or 0.0)
    if t1 <= t0:
        # 单帧类工具（OCR/检测）：给一个最小可审计区间，避免零宽条目被丢弃。
        t1 = min(duration or t0 + 0.25, t0 + 0.25)
    span = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
    if lane == "indexed":
        span["source"] = str(tool)
    elif lane == "sampled":
        span["tool"] = str(tool)
        span["density"] = {
            "count": max(1, int(frames or 1)),
            "fps": round(float(fps or 0.0), 6),
        }
    elif lane == "inspected":
        span["precision"] = "frame" if tool == "read_frame_text" else "fine"
        if fps:
            span["fps"] = round(float(fps), 6)
    elif lane == "measured":
        span["metric"] = "gap"
        span["method"] = "bbox_gap_pixel_heuristic"
        span["validity"] = "valid"
    return coverage_mod.merge(cov, {lane: [span]})


# ---------------------------------------------------------------------------
# 043 T069/T070 typed CoverageCube adapter (additive; legacy map above remains)
# ---------------------------------------------------------------------------


def question_id_for(text: str) -> str:
    """Stable question key; the original bilingual/user text stays on the Cube."""
    normalized = " ".join(str(text or "").split()) or "legacy_unspecified_question"
    return "q_" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]


def method_for_tool(tool: str, parameters: Mapping[str, Any] | None = None):
    """MethodRef for the existing tool implementation, including actual arguments."""
    from ...evidence.graph import MethodRef

    name = str(tool or "unknown")
    capability = {
        "scan": "vision.scan",
        "dense_frames": "vision.dense_frames",
        "zoom": "vision.zoom",
        "measure_gap_window": "measure.gap",
    }.get(name, f"tool.{name}"[:120])
    raw = json.dumps(dict(parameters or {}), ensure_ascii=False, sort_keys=True, default=str)
    return MethodRef(
        capability_id=capability,
        capability_version="1.0.0",
        provider_id="legacy-agent-runtime",
        provider_version="1",
        parameters_hash="sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    )


def full_frame_roi(**overrides: Any):
    from ...evidence.graph import ROI

    values: dict[str, Any] = {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": None,
        "frame_height": None,
        "srid": None,
        "target_entity_ids": [],
        "target_tracklet_ids": [],
    }
    values.update(overrides)
    return ROI(**values)


def bounding_box_roi(
    region: Sequence[float],
    *,
    frame_width: int | None = None,
    frame_height: int | None = None,
    target_entity_ids: Sequence[str] = (),
    target_tracklet_ids: Sequence[str] = (),
):
    """Adapt the existing zoom tool's pixel ``x,y,w,h`` without guessing a center ROI."""
    if len(region) != 4:
        raise ValueError("zoom region must be x,y,w,h")
    x, y, width, height = (float(value) for value in region)
    return full_frame_roi(
        kind="bounding_box",
        coordinate_space="pixel_xyxy",
        bbox=[x, y, x + width, y + height],
        frame_width=frame_width,
        frame_height=frame_height,
        target_entity_ids=list(target_entity_ids),
        target_tracklet_ids=list(target_tracklet_ids),
    )


def _indices(values: Sequence[int] | None, size: int) -> list[int] | None:
    if values is None:
        return None
    result = [int(value) for value in values]
    if len(set(result)) != len(result) or any(value < 0 or value >= size for value in result):
        raise ValueError("frame indices must be unique and inside the decoded frame list")
    return result


def synthesized_source_frames(
    *,
    source_id: str,
    observation_id: str,
    timebase_id: str,
    timebase_version: str,
    timestamps: Sequence[float],
    frame_artifact_refs: Sequence[Any],
    reason: Any = None,
    as_dicts: bool = False,
) -> list[Any]:
    """Build monotonic collision-free legacy_unverified SourceFrameLocators."""
    from ...media.source_frames import (
        ArtifactRef as MediaArtifactRef,
        LocalizedText,
        SourceFrameReason,
        legacy_unverified_frame,
    )

    fallback_reason = reason or SourceFrameReason(
        code="legacy_unverified",
        text=LocalizedText(
            zh="旧工具只有估计时刻，没有可验证的源帧 PTS",
            en="Legacy tool timestamp without verifiable source-frame PTS",
        ),
    )
    obs_slot = int(hashlib.sha256(str(observation_id).encode("utf-8")).hexdigest()[:4], 16)
    next_presentation = 0
    locators: list[Any] = []
    for index, at in enumerate(timestamps):
        artifact = frame_artifact_refs[index] if index < len(frame_artifact_refs) else None
        if artifact is None:
            locators.append(None)
            continue
        artifact_payload = (
            artifact.model_dump(mode="json")
            if hasattr(artifact, "model_dump") else dict(artifact)
        )
        legacy_presentation = max(
            next_presentation,
            max(0, round(float(at) * 1000)) * 100_000_000 + obs_slot * 1000 + index,
        )
        next_presentation = legacy_presentation + 1
        locators.append(legacy_unverified_frame(
            source_id=source_id,
            timebase_id=timebase_id,
            timebase_version=timebase_version,
            presentation_index=legacy_presentation,
            normalized_t_s=float(at),
            frame_artifact_ref=MediaArtifactRef(**artifact_payload),
            reason=fallback_reason,
        ))
    if as_dicts:
        return [
            loc.model_dump(mode="json") if hasattr(loc, "model_dump") else loc
            for loc in locators
        ]
    return locators


def observation_from_frames(
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    observation_id: str,
    tool_invocation_id: str,
    source_id: str,
    timebase_id: str,
    timebase_version: str,
    window: Any,
    roi: Any,
    modality: str,
    method: Any,
    timestamps: Sequence[float],
    decoded_frame_count: int,
    model_input_frame_count: int,
    semantic_success_frame_count: int,
    source_frames: Sequence[Any] | None = None,
    frame_artifact_refs: Sequence[Any] | None = None,
    model_input_indices: Sequence[int] | None = None,
    semantic_success_indices: Sequence[int] | None = None,
    actual_input_manifest_ref: Any = None,
    observation_type: str = "visual",
    semantic_status: str = "succeeded",
    validity: str = "valid",
    validity_reason_code: str | None = None,
    question_text: str = "",
    payload_fields: Mapping[str, Any] | None = None,
    quotes: Sequence[Any] = (),
    content_hash: str = "",
    created_at: datetime | None = None,
):
    """Build an Observation from actual decoded/model-input/semantic-success facts.

    If real T166 locators are unavailable, a caller may supply actual frame artifact
    hashes; the adapter then uses ``legacy_unverified_frame`` and never invents PTS.
    With neither locators nor artifacts, ``source_frame=None`` is retained as legacy.
    Successful visual coverage contains only semantic-success indices, never every
    decoded frame by implication.
    """
    from ...evidence.graph import (
        Acquisition,
        Observation,
        ObservationPayload,
        ObservationValidity,
        ObservedInstant,
    )
    from ...media.source_frames import (
        LocalizedText,
        SourceFrameReason,
    )

    times = [float(value) for value in timestamps]
    size = len(times)
    if size == 0 or decoded_frame_count != size:
        raise ValueError("decoded_frame_count must equal the actual timestamp list")
    if min(decoded_frame_count, model_input_frame_count, semantic_success_frame_count) < 0:
        raise ValueError("frame counts cannot be negative")
    if semantic_success_frame_count > model_input_frame_count:
        raise ValueError("semantic success cannot exceed model inputs")
    if source_frames is not None and len(source_frames) != size:
        raise ValueError("source_frames must align with decoded timestamps")
    if frame_artifact_refs is not None and len(frame_artifact_refs) != size:
        raise ValueError("frame artifacts must align with decoded timestamps")

    model_indices = _indices(model_input_indices, size)
    success_indices = _indices(semantic_success_indices, size)
    if model_indices is None and model_input_frame_count == size:
        model_indices = list(range(size))
    if success_indices is None and semantic_status == "succeeded":
        if semantic_success_frame_count == size:
            success_indices = list(range(size))
        elif model_indices is not None and semantic_success_frame_count == len(model_indices):
            success_indices = list(model_indices)
        else:
            raise ValueError("partial semantic success requires explicit successful frame indices")
    if success_indices is not None and len(success_indices) != semantic_success_frame_count:
        raise ValueError("semantic-success indices and count differ")
    if model_indices is not None and len(model_indices) != model_input_frame_count:
        raise ValueError("model-input indices and count differ")
    if success_indices is not None and model_indices is not None:
        if not set(success_indices).issubset(model_indices):
            raise ValueError("semantic-success frames must be actual model inputs")

    reason = SourceFrameReason(
        code="legacy_unverified",
        text=LocalizedText(
            zh="旧工具只有估计时刻，没有可验证的源帧 PTS",
            en="Legacy tool timestamp without verifiable source-frame PTS",
        ),
    )
    points: list[ObservedInstant] = []
    retained_indices = list(range(size)) if semantic_status != "succeeded" else list(success_indices or [])
    synthesized = (
        synthesized_source_frames(
            source_id=source_id,
            observation_id=observation_id,
            timebase_id=timebase_id,
            timebase_version=timebase_version,
            timestamps=times,
            frame_artifact_refs=frame_artifact_refs,
            reason=reason,
        )
        if source_frames is None and frame_artifact_refs is not None else None
    )
    for index in retained_indices:
        at = times[index]
        if not window.t_start <= at < window.t_end:
            raise ValueError("actual frame timestamp outside coverage window")
        locator = (
            source_frames[index] if source_frames is not None
            else (synthesized[index] if synthesized is not None else None)
        )
        frame_no = None
        if locator is not None and locator.clock_source != "synthesized_unverified":
            frame_no = locator.presentation_index
        locator_payload = (
            locator.model_dump(mode="json") if hasattr(locator, "model_dump") else locator
        )
        points.append(ObservedInstant(
            t=at,
            frame_no=frame_no,
            observation_id=observation_id,
            source_frame=locator_payload,
        ))

    fields = dict(payload_fields or {})
    if question_text.strip():
        fields["question_text"] = question_text.strip()
    fields.update({
        "model_input_indices": model_indices,
        "semantic_success_indices": success_indices,
        "legacy_unverified": any(
            point.source_frame is None
            or point.source_frame.clock_source == "synthesized_unverified"
            or not point.source_frame.boundary_eligible
            for point in points
        ),
    })
    artifacts = [
        artifact.model_dump(mode="json") if hasattr(artifact, "model_dump") else artifact
        for artifact in (frame_artifact_refs or ())
        if artifact is not None
    ]
    return Observation(
        observation_id=observation_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        observation_type=observation_type,
        tool_invocation_id=tool_invocation_id,
        source_id=source_id,
        content_hash=content_hash or hashlib.sha256(
            f"{source_id}|{timebase_id}|{timebase_version}|{times}".encode("utf-8"),
        ).hexdigest()[:16],
        timebase_id=timebase_id,
        window=window,
        timestamps=points,
        roi=roi,
        modality=modality,
        method=method,
        raw_artifact_refs=artifacts,
        payload=ObservationPayload(
            summary=None,
            quotes=list(quotes),
            fields=fields,
            acquisition=Acquisition(
                decoded_frame_count=decoded_frame_count,
                model_input_frame_count=model_input_frame_count,
                semantic_success_frame_count=semantic_success_frame_count,
                actual_input_manifest_ref=actual_input_manifest_ref,
            ),
        ),
        validity=ObservationValidity(state=validity, reason_code=validity_reason_code),
        semantic_status=semantic_status,
        created_at=created_at or datetime.now(timezone.utc),
        supersedes=[],
    )


def commit_observation(cube: Any, observation: Any, **kwargs: Any):
    """Compatibility wrapper around the domain Cube's typed commit API."""
    return cube.commit(observation, **kwargs)


def compensate_observation(cube: Any, target_coverage_id: str, **kwargs: Any):
    """Roll a previously committed success back to failed or derived unknown."""
    return cube.compensate_failure(target_coverage_id, **kwargs)


def coverage_cube_state(cube: Any) -> dict[str, Any]:
    """Serializable audit projection; no pixels, credentials or second event ledger."""
    if cube is None:
        return {}
    return {
        "coverage_cube_id": cube.coverage_cube_id,
        "investigation_id": cube.investigation_id,
        "revision": cube.revision,
        "as_of": cube.as_of.isoformat() if cube.as_of else None,
        "observation_ids": list(cube.observation_ids),
        "question_texts": dict(cube.question_texts),
        "records": [item.model_dump(mode="json") for item in cube.records],
        "source_observations": {
            coverage_id: item.model_dump(mode="json")
            for coverage_id, item in cube.source_observations.items()
        },
        "failed_history": [item.model_dump(mode="json") for item in cube.failed_history],
        "negative_assessments": [
            item.model_dump(mode="json") for item in cube.negative_assessments
        ],
    }


def summary(cov: dict[str, Any]) -> dict[str, Any]:
    """覆盖图的紧凑快照（进提示词/答案，不带像素）。"""
    parts = coverage_mod.partition(cov)
    duration = float(cov.get("duration_s") or 0.0)
    return {
        "duration_s": round(duration, 3),
        "accounted_s": round(float(cov.get("accounted_s") or 0.0), 3),
        "ratio": coverage_mod.ratio(cov),
        "partition_s": {k: round(v, 3) for k, v in parts.items()},
        "statement": coverage_mod.describe(cov, "zh"),
    }


def unseen(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """用户视角的「未看」：从未触碰 ∪ 只抽样/仅索引 ∪ 取证失败。

    按优先级分段去重（failed > unknown > not_fine），避免微小的 unknown 尾部
    经重叠合并后把整段已抽样（sampled）区间误标为「未看（unknown）」（053 FR-006）。
    """
    raw_gaps = coverage_mod.gaps(cov)
    duration = float(cov.get("duration_s") or 0.0)
    failed_spans = coverage_mod.normalize(
        [(float(g.get("t_start") or 0.0), float(g.get("t_end") or 0.0))
         for g in raw_gaps if g.get("kind") == "failed"],
        duration,
    )
    unknown_spans = coverage_mod.subtract(
        [(float(g.get("t_start") or 0.0), float(g.get("t_end") or 0.0))
         for g in raw_gaps if g.get("kind") != "failed"],
        failed_spans,
        duration,
    )
    not_fine_spans = coverage_mod.subtract(
        [(float(g.get("t_start") or 0.0), float(g.get("t_end") or 0.0))
         for g in not_fine(cov)],
        [*failed_spans, *unknown_spans],
        duration,
    )
    out = [
        *[
            {"t_start": round(a, 3), "t_end": round(b, 3), "kind": "failed"}
            for a, b in failed_spans if b - a > coverage_mod.MIN_SPAN_S
        ],
        *[
            {"t_start": round(a, 3), "t_end": round(b, 3), "kind": "unknown"}
            for a, b in unknown_spans if b - a > coverage_mod.MIN_SPAN_S
        ],
        *[
            {"t_start": round(a, 3), "t_end": round(b, 3), "kind": "not_fine"}
            for a, b in not_fine_spans if b - a > coverage_mod.MIN_SPAN_S
        ],
    ]
    out.sort(key=lambda item: (item["t_start"], item["t_end"]))
    return out


def not_fine(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """「没有细看/测量」的区间：抽样/仅索引/未知。

    用于回答里区分「看过（含抽样）」与「真的逐帧看过」；否定性结论仍只由
    `coverage.is_negative_ready` 放行。
    """
    duration = float(cov.get("duration_s") or 0.0)
    fine: list[tuple[float, float]] = []
    for lane in ("inspected", "measured"):
        for item in cov.get(lane) or []:
            fine.append((float(item.get("t_start", 0.0)), float(item.get("t_end", 0.0))))
    spans = coverage_mod.complement(fine, duration)
    return [{"t_start": round(a, 3), "t_end": round(b, 3), "kind": "not_fine"}
            for a, b in spans if b - a > coverage_mod.MIN_SPAN_S]


def coverage_block(cov: dict[str, Any], *, lang: str = "zh", goal: str = "") -> str:
    """渲染给模型看的「工作集」：只有 map + 目标，没有历史像素。"""
    s = summary(cov)
    u = unseen(cov)
    nf = not_fine(cov)
    if str(lang).lower() == "en":
        unseen_txt = (", ".join(f"{g['t_start']:.1f}-{g['t_end']:.1f}s" for g in u[:8])
                      or "none")
        not_fine_txt = (", ".join(f"{g['t_start']:.1f}-{g['t_end']:.1f}s" for g in nf[:8])
                        or "none")
        return (
            "Current working set (coverage map only; this is NOT pixels and NOT a "
            "substitute for looking):\n"
            f"- video: {s['duration_s']:.1f}s\n"
            f"- inspected: {s['partition_s']['inspected']:.1f}s; "
            f"measured: {s['partition_s']['measured']:.1f}s; "
            f"sampled: {s['partition_s']['sampled']:.1f}s; "
            f"index only (motion_map): {s['partition_s']['indexed']:.1f}s; "
            f"unknown: {s['partition_s']['unknown']:.1f}s\n"
            f"- unseen/failed spans: {unseen_txt}\n"
            f"- spans not closely inspected/measured: {not_fine_txt}\n"
            f"- goal: {goal or '(this turn)'}\n"
            "Rules: do not repeat pixel descriptions from earlier turns; use this map to "
            "choose the next window. Never say 'nothing there' for an unseen span."
        )
    unseen_txt = ("、".join(f"{g['t_start']:.1f}–{g['t_end']:.1f}s" for g in u[:8])
                  or "无")
    not_fine_txt = ("、".join(f"{g['t_start']:.1f}–{g['t_end']:.1f}s" for g in nf[:8])
                    or "无")
    return (
        "当前工作集（只有覆盖图；这不是像素，也不能代替去看）：\n"
        f"- 视频：{s['duration_s']:.1f}s\n"
        f"- 细看 {s['partition_s']['inspected']:.1f}s；测量 "
        f"{s['partition_s']['measured']:.1f}s；抽样 {s['partition_s']['sampled']:.1f}s；"
        f"仅索引(motion_map) {s['partition_s']['indexed']:.1f}s；未知 "
        f"{s['partition_s']['unknown']:.1f}s\n"
        f"- 未看/失败区间：{unseen_txt}\n"
        f"- 未细看/未测量区间：{not_fine_txt}\n"
        f"- 目标：{goal or '（本轮）'}\n"
        "规则：不要复述上一轮的画面描述；用这张图决定下一段看哪里。"
        "未看区间不得说成“没有”。"
    )


def _footer_spans(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """合并 unseen + not_fine 的去重区间列表（answer_footer 的内部助手）。"""
    u = unseen(cov)
    nf = not_fine(cov)
    merged: list[dict[str, Any]] = []
    for item in [*u, *nf]:
        merged.append({"t_start": round(float(item.get("t_start") or 0.0), 3),
                       "t_end": round(float(item.get("t_end") or 0.0), 3)})
    merged.sort(key=lambda x: (x["t_start"], x["t_end"]))
    dedup: list[dict[str, Any]] = []
    for item in merged:
        if dedup and item["t_start"] <= dedup[-1]["t_end"] + 1e-6:
            dedup[-1]["t_end"] = max(dedup[-1]["t_end"], item["t_end"])
        else:
            dedup.append(dict(item))
    return dedup


def _footer_line(cov: dict[str, Any], lang: str) -> str:
    """单条覆盖尾注文本（不含前导换行）；没有缺口返回空串。"""
    dedup = _footer_spans(cov)
    if not dedup:
        return ""
    spans = "、".join(f"{g['t_start']:.1f}–{g['t_end']:.1f}s" for g in dedup[:8])
    if str(lang).lower() == "en":
        return f"Unseen / not closely inspected: {spans} (this is not evidence of absence)."
    return f"未看/未细看区间：{spans}（这部分不能当作“没有”）。"


def answer_footer(cov: dict[str, Any], *, lang: str = "zh") -> str:
    """回答末尾的未看提示（只一行；没有未看就不加）。

    详细分区数据仍在 `evidence_coverage` 结构化字段里；正文不再自动贴整段统计，
    避免“覆盖声明”盖过回答本身（用户反馈：读起来还是观察档）。

    多源（cov 带 ``per_source_coverage``）时逐段分别声明，不合并到单时间轴——
    否则会产生"全局未看 0–14s"与模型"已扫完全片"冲突的断言（容器实测缺陷）。
    """
    per_source = cov.get("per_source_coverage") if isinstance(cov, Mapping) else None
    if isinstance(per_source, Mapping) and len(per_source) >= 2:
        is_en = str(lang).lower() == "en"
        rows: list[str] = []
        for sid, item in sorted(per_source.items(),
                                key=lambda kv: (kv[1] or {}).get("ordinal", 999)):
            sub_cov = (item or {}).get("coverage") or {}
            line = _footer_line(sub_cov, lang)
            if not line:
                continue
            seg = int((item or {}).get("ordinal") or 0)
            label = (f"segment {seg} ({sid})" if is_en else f"第{seg}段（{sid}）") if seg else str(sid)
            rows.append(f"- {label}: {line}")
        if not rows:
            return ""
        header = ("Per-source coverage (not merged across videos):" if is_en
                  else "逐源覆盖声明（不跨视频合并）：")
        return "\n\n" + header + "\n" + "\n".join(rows)
    line = _footer_line(cov, lang)
    return ("\n\n" + line) if line else ""


def memory_state(
    cov: dict[str, Any], *, video_id: str = "", coverage_cube: Any = None,
) -> dict[str, Any]:
    """下一轮需要的状态：覆盖图 + 未看 + 兼容 012 的 scanned_ranges。"""
    inspected: list[dict[str, Any]] = []
    for item in cov.get("inspected") or []:
        inspected.append({"t_start": item.get("t_start"), "t_end": item.get("t_end"),
                          "mode": "fine"})
    state = {
        "video_id": str(video_id or ""),
        "coverage": cov,
        "coverage_summary": summary(cov),
        "unseen": unseen(cov),
        "not_fine": not_fine(cov),
        "scanned_ranges": inspected,
    }
    if coverage_cube is not None:
        state["coverage_cube"] = coverage_cube_state(coverage_cube)
    return state


__all__ = [
    "DEFAULT_CALLS_CAP",
    "DEFAULT_CALLS_FLOOR",
    "DEFAULT_CALLS_PER_MINUTE",
    "EvidenceBudget",
    "TIER_MULTIPLIER",
    "answer_footer",
    "bounding_box_roi",
    "clamp_tier",
    "commit_observation",
    "compensate_observation",
    "coverage_block",
    "coverage_cube_state",
    "empty_coverage",
    "for_video",
    "full_frame_roi",
    "memory_state",
    "method_for_tool",
    "not_fine",
    "note_coverage",
    "observation_from_frames",
    "question_id_for",
    "should_use_agent_loop",
    "summary",
    "tier_for_context",
    "unseen",
]
