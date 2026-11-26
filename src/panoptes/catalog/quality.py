"""BUILD 质量门（033 · T025 · G2）。

四个门，任何一个不达标，调用方必须把该 stage 记为 `failed`，**不得写 `ready`**：

| 门 | 门槛 | 为什么是这条线 |
|---|---|---|
| `timebase_drift` | 漂移 **< 1 帧** | 超过一帧，帧号与证据指针就会互指 |
| `shot_coverage` | 镜头覆盖 **= 100%** | 有缺口就可能漏掉整段，不能宣称"全片分镜" |
| `track_continuity` | 连续率 **≥ 给定门槛** | 断续轨迹支撑不了停留/交接结论 |
| `ocr_confidence` | 置信**中位数 ≥ 给定门槛** | 均值会被少量高置信字拉高，中位数更接近"一般能读" |

三条纪律：

1. **未验证 ≠ 通过**：没有检查项、没有测量值、没有样本时一律 `ok=False`，
   并在 `note_*` 里写清"缺什么"，不拿 0 或 100% 冒充；
2. **不猜量纲**：OCR 置信按本仓库约定是 0–1；收到 0–100 的分布直接判失败并说明
   疑似量纲错了，**不静默归一化**；
3. **结构化 + 双语**：每条结果都带 `name/ok/value/threshold/unit/note_zh/note_en`，
   `gate()` 汇总成可持久化的报告（`to_dict()` 可直接进 catalog.json）。

时间戳工具 `utc_now()` 放在本模块（无内部依赖），`stages` 与 `store` 复用，
避免子模块互相 import 造成环。

043 T090 另提供可选的 `source_quality_gate()`：在旧 `gate()` 形状不变的前提下，
交叉核对 T166 SourceFrameLocatorManifest、T069 CoverageCube 和 T016 BudgetLedger
快照，追加真实 PTS/timing/seek、四类 acquisition、有效性/覆盖/成本及自由文本披露。
容器 fps/duration 只保留为 hint；缺实测 PTS 只能 legacy/unverified。
"""

from __future__ import annotations

import copy
import statistics
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..agent.session.budget import DIMENSIONS
from ..evidence.coverage import CoverageCube, CoverageObservation
from ..media.source_frames import (
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    validate_manifest_dict,
)

#: 时基漂移门：漂移秒数 < 一个帧时长。
TIMEBASE_DRIFT = "timebase_drift"
#: 镜头覆盖门：覆盖秒数 = 全片秒数。
SHOT_COVERAGE = "shot_coverage"
#: 轨迹连续率门。
TRACK_CONTINUITY = "track_continuity"
#: OCR 置信分布门（看中位数）。
OCR_CONFIDENCE = "ocr_confidence"

#: 四个门的固定顺序（报告与测试按这个顺序读）。
CHECK_NAMES: tuple[str, ...] = (
    TIMEBASE_DRIFT, SHOT_COVERAGE, TRACK_CONTINUITY, OCR_CONFIDENCE,
)

#: 浮点比较容差：覆盖 100% 允许 1e-9 的二进制浮点误差，不放过真的缺口。
EPS = 1e-9


def utc_now() -> str:
    """UTC 秒级时间戳（与仓库既有 `YYYY-MM-DDTHH:MM:SSZ` 口径一致）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass(frozen=True)
class QualityCheck:
    """一条质量门结果。`value`/`threshold` 为 `None` 表示"这条没测出来"。"""

    name: str
    ok: bool
    value: float | None = None
    threshold: float | None = None
    unit: str = ""
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        if not str(self.name or "").strip():
            raise ValueError("质量门结果必须有 name")
        if not isinstance(self.ok, bool):
            raise TypeError(f"质量门 {self.name} 的 ok 必须是 bool，收到 {type(self.ok).__name__}")
        for label, text in (("note_zh", self.note_zh), ("note_en", self.note_en)):
            if not str(text or "").strip():
                raise ValueError(f"质量门 {self.name} 缺少 {label}（用户可见文案必须双语）")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "value": self.value,
            "threshold": self.threshold,
            "unit": self.unit,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


@dataclass(frozen=True)
class QualityReport:
    """一次 `gate()` 的汇总：任一失败即整体失败。"""

    ok: bool
    checks: tuple[QualityCheck, ...] = ()
    failed: tuple[str, ...] = ()
    checked_at: str = ""
    #: 源质量报告的可选加法字段；旧 `gate()` 保持空映射和原有序列化形状。
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def summary_zh(self) -> str:
        if not self.checks:
            return "没有质量检查项：未验证不能当通过"
        if self.ok:
            return f"{len(self.checks)} 项质量门全部通过"
        return f"{len(self.failed)} 项质量门未通过：{'、'.join(self.failed)}"

    @property
    def summary_en(self) -> str:
        if not self.checks:
            return "no quality checks ran: unverified is not passed"
        if self.ok:
            return f"all {len(self.checks)} quality gates passed"
        return f"{len(self.failed)} quality gate(s) failed: {', '.join(self.failed)}"

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "ok": self.ok,
            "checks": [check.to_dict() for check in self.checks],
            "failed": list(self.failed),
            "checked_at": self.checked_at,
            "summary_zh": self.summary_zh,
            "summary_en": self.summary_en,
        }
        for key, value in self.details.items():
            if key in data:
                raise ValueError(f"质量报告扩展字段不能覆盖基础字段：{key}")
            data[key] = copy.deepcopy(value)
        return data


def _number(value: Any) -> float | None:
    """只接受真实数字（bool 不算）；解析不了返回 None，由各门如实报"没测出来"。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check_timebase_drift(drift_s: Any, frame_duration_s: Any) -> QualityCheck:
    """时基漂移门：|drift| < 1 帧才算通过。

    `value`/`threshold` 用**帧**做单位（`unit="frame"`），秒数写在 `note_*` 里；
    没有测量值或帧时长无效时判失败，不把"没测"当成 0 漂移。
    """
    frame = _number(frame_duration_s)
    if frame is None or frame <= 0:
        return QualityCheck(
            name=TIMEBASE_DRIFT, ok=False, value=None, threshold=None, unit="frame",
            note_zh=f"帧时长无效（{frame_duration_s!r}），无法判定漂移是否小于 1 帧",
            note_en=(f"frame duration is invalid ({frame_duration_s!r}); cannot tell whether "
                     "drift stays under one frame"),
        )
    drift = _number(drift_s)
    if drift is None:
        return QualityCheck(
            name=TIMEBASE_DRIFT, ok=False, value=None, threshold=1.0, unit="frame",
            note_zh="没有时基漂移测量值；缺测量不等于漂移为 0",
            note_en="no timebase drift measurement is available; missing is not zero",
        )
    frames = abs(drift) / frame
    ok = frames < 1.0
    return QualityCheck(
        name=TIMEBASE_DRIFT, ok=ok, value=round(frames, 4), threshold=1.0, unit="frame",
        note_zh=(f"时基漂移 {abs(drift):.3f}s ≈ {frames:.2f} 帧"
                 f"（门槛 <1 帧，约 {frame:.4f}s/帧）"),
        note_en=(f"timebase drift {abs(drift):.3f}s ≈ {frames:.2f} frames "
                 f"(threshold <1 frame, about {frame:.4f}s per frame)"),
    )


def check_shot_coverage(covered_s: Any, total_s: Any) -> QualityCheck:
    """镜头覆盖门：必须 100%（允许 1e-9 浮点误差）。

    覆盖超过 100% 判通过但留提示（可能是重复计入），不静默裁剪成 100%。
    """
    total = _number(total_s)
    if total is None or total <= 0:
        return QualityCheck(
            name=SHOT_COVERAGE, ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"全片时长无效（{total_s!r}），无法判定镜头覆盖",
            note_en=f"total duration is invalid ({total_s!r}); cannot judge shot coverage",
        )
    covered = _number(covered_s)
    if covered is None or covered < 0:
        return QualityCheck(
            name=SHOT_COVERAGE, ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"镜头覆盖秒数无效（{covered_s!r}），不能当成 100%",
            note_en=f"covered seconds are invalid ({covered_s!r}); that is not 100%",
        )
    ratio = covered / total
    ok = ratio >= 1.0 - EPS
    warning_zh = "；覆盖超过 100%，疑似重复计入，需核对" if ratio > 1.0 + EPS else ""
    warning_en = "; coverage exceeds 100%, possibly double counted, needs checking" if ratio > 1.0 + EPS else ""
    return QualityCheck(
        name=SHOT_COVERAGE, ok=ok, value=round(ratio, 6), threshold=1.0, unit="ratio",
        note_zh=(f"镜头覆盖 {ratio * 100:.3f}%（{covered:.3f}s / {total:.3f}s，门槛 100%）{warning_zh}"),
        note_en=(f"shot coverage {ratio * 100:.3f}% ({covered:.3f}s / {total:.3f}s, "
                 f"threshold 100%){warning_en}"),
    )


def check_track_continuity(rate: Any, min_rate: Any) -> QualityCheck:
    """轨迹连续率门：`rate >= min_rate`，两者都必须在 0–1。

    没有轨迹时 `rate=None` 判失败——"没有轨迹"支撑不了连续率结论，
    不能写成 0%，更不能写成 100%。
    """
    threshold = _number(min_rate)
    if threshold is None or not 0.0 <= threshold <= 1.0:
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=None, threshold=None, unit="ratio",
            note_zh=f"连续率门槛无效（{min_rate!r}），无法判定",
            note_en=f"continuity threshold is invalid ({min_rate!r}); cannot judge",
        )
    value = _number(rate)
    if value is None:
        if rate is None:
            note_zh = "没有轨迹，无法计算连续率；空轨迹不是 0%，也不是 100%"
            note_en = ("no tracks are available, so continuity cannot be computed; "
                       "empty is neither 0% nor 100%")
        else:
            note_zh = f"连续率无效（{rate!r}），不能当成 0% 或 100%"
            note_en = f"continuity rate is invalid ({rate!r}); that is neither 0% nor 100%"
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=None, threshold=threshold, unit="ratio",
            note_zh=note_zh, note_en=note_en,
        )
    if not 0.0 <= value <= 1.0:
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=round(value, 6), threshold=threshold, unit="ratio",
            note_zh=f"连续率 {value!r} 不在 0–1 区间，疑似口径错误",
            note_en=f"continuity rate {value!r} is outside 0–1, likely a different unit",
        )
    ok = value >= threshold - EPS
    return QualityCheck(
        name=TRACK_CONTINUITY, ok=ok, value=round(value, 6), threshold=threshold, unit="ratio",
        note_zh=f"轨迹连续率 {value * 100:.1f}%（门槛 {threshold * 100:.1f}%）",
        note_en=f"track continuity {value * 100:.1f}% (threshold {threshold * 100:.1f}%)",
    )


def _ocr_median(dist: Any) -> tuple[float | None, int]:
    """从分布里取中位数与样本数。认三种输入：样本序列、含中位数的映射、含 samples 的映射。"""
    if isinstance(dist, Mapping):
        for key in ("median", "p50", "0.5"):
            if key in dist:
                median = _number(dist.get(key))
                count = _number(dist.get("n")) if dist.get("n") is not None else 0
                return median, int(count or 0)
        samples = dist.get("samples", dist.get("values"))
        if isinstance(samples, Sequence) and not isinstance(samples, (str, bytes)):
            return _sequence_median(samples)
        return None, 0
    if isinstance(dist, Sequence) and not isinstance(dist, (str, bytes, bytearray)):
        return _sequence_median(dist)
    return None, 0


def _sequence_median(samples: Sequence[Any]) -> tuple[float | None, int]:
    values = [_number(item) for item in samples]
    if not values or any(value is None for value in values):
        return None, len(values)
    return float(statistics.median(values)), len(values)  # type: ignore[arg-type]


def check_ocr_confidence(dist: Any, min_median: Any) -> QualityCheck:
    """OCR 置信门：**中位数** ≥ 门槛（不是均值）。

    `dist` 可以是置信度样本序列，或 `{"median": ...}` / `{"samples": [...]}` 形式。
    置信度按本仓库约定是 0–1；收到 0–100 的分布直接判失败并说明疑似量纲错误，
    不做静默归一化。空分布/无中位数同样判失败。
    """
    threshold = _number(min_median)
    if threshold is None or not 0.0 <= threshold <= 1.0:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=None, threshold=None, unit="ratio",
            note_zh=f"OCR 置信门槛无效（{min_median!r}），无法判定",
            note_en=f"OCR confidence threshold is invalid ({min_median!r}); cannot judge",
        )
    median, count = _ocr_median(dist)
    if median is None:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=None, threshold=threshold, unit="ratio",
            note_zh="没有 OCR 置信分布（或分布缺中位数），不能宣称置信度达标",
            note_en="no OCR confidence distribution (or no median in it); cannot claim confidence is acceptable",
        )
    if not 0.0 <= median <= 1.0:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=round(median, 4), threshold=threshold, unit="ratio",
            note_zh=(f"OCR 置信中位数 {median:.4f} 不在 0–1 区间，"
                     "疑似用了 0–100 量纲；不猜、不归一化"),
            note_en=(f"OCR median confidence {median:.4f} is outside 0–1, "
                     "probably a 0–100 scale; not guessing or normalising"),
        )
    ok = median >= threshold - EPS
    suffix_zh = f"，样本 {count} 条" if count else ""
    suffix_en = f", {count} samples" if count else ""
    return QualityCheck(
        name=OCR_CONFIDENCE, ok=ok, value=round(median, 4), threshold=threshold, unit="ratio",
        note_zh=f"OCR 置信中位数 {median:.4f}（门槛 {threshold:.4f}{suffix_zh}）",
        note_en=f"OCR median confidence {median:.4f} (threshold {threshold:.4f}{suffix_en})",
    )


def gate(checks: Iterable[QualityCheck], *, clock: Callable[[], str] | None = None) -> QualityReport:
    """汇总质量门：**任一失败即整体失败**；没有检查项也判失败（未验证≠通过）。"""
    items: list[QualityCheck] = []
    for check in checks:
        if not isinstance(check, QualityCheck):
            raise TypeError(f"gate 只接受 QualityCheck，收到 {type(check).__name__}")
        items.append(check)
    failed = tuple(check.name for check in items if not check.ok)
    return QualityReport(
        ok=bool(items) and not failed,
        checks=tuple(items),
        failed=failed,
        checked_at=(clock or utc_now)(),
    )


# ---------------------------------------------------------------------------
# 043 T090：所有 BUILD stage 共用的实测源质量记录
# ---------------------------------------------------------------------------

SOURCE_FRAME_MANIFEST = "source_frame_manifest"
SOURCE_TIMING = "source_timing"
SOURCE_FRAMES = "source_frames"
SOURCE_SEEK = "source_seek"
SOURCE_ACQUISITION = "source_acquisition"
SOURCE_COVERAGE = "source_coverage"
SOURCE_COST = "source_cost"
SOURCE_QUALITY_CHECK_NAMES: tuple[str, ...] = (
    SOURCE_FRAME_MANIFEST,
    SOURCE_TIMING,
    SOURCE_FRAMES,
    SOURCE_SEEK,
    SOURCE_ACQUISITION,
    SOURCE_COVERAGE,
    SOURCE_COST,
)
SOURCE_STAGES: tuple[str, ...] = (
    "timebase", "shot", "detect", "track", "ocr", "asr", "embedding", "semantic",
)
_SOURCE_STAGE_ALIASES = {
    "timebase": "timebase",
    "shot": "shot",
    "shots": "shot",
    "detect": "detect",
    "track": "track",
    "tracks": "track",
    "ocr": "ocr",
    "asr": "asr",
    "embedding": "embedding",
    "embed": "embedding",
    "semantic": "semantic",
}


def canonical_source_stage(stage: Any) -> str:
    """归一 033 旧名与 043 名称；未知 stage 不猜测、不套用视觉门。"""
    raw = str(stage or "").strip().lower()
    try:
        return _SOURCE_STAGE_ALIASES[raw]
    except KeyError:
        allowed = ", ".join(SOURCE_STAGES)
        raise ValueError(f"未知源质量 stage {stage!r}（支持：{allowed} 及 shots/tracks/embed）") from None


def disclose_model_free_text(value: str | None) -> dict[str, Any]:
    """保留自由文本原文和明确的非权威披露；绝不在这里改写模型 Artifact。"""
    if value is None:
        return {
            "present": False,
            "text": None,
            "authority": "not_applicable",
            "disclosure_zh": "本次阶段没有返回模型自由文本。",
            "disclosure_en": "No model free text was returned by this stage.",
        }
    return {
        "present": True,
        "text": str(value),
        "authority": "unverified_model_text",
        "disclosure_zh": "以下是模型自由文本，仅供审阅；未改写为模型产物，也不是独立证据或确定性结论。",
        "disclosure_en": (
            "The following is unverified model free text for review only; it was not rewritten "
            "into a model artifact and is neither independent evidence nor a deterministic conclusion."
        ),
    }


def _source_check(
    name: str,
    ok: bool,
    *,
    value: float | int | None,
    unit: str,
    note_zh: str,
    note_en: str,
    threshold: float | int | None = None,
) -> QualityCheck:
    return QualityCheck(
        name=name,
        ok=bool(ok),
        value=float(value) if value is not None else None,
        threshold=float(threshold) if threshold is not None else None,
        unit=unit,
        note_zh=note_zh,
        note_en=note_en,
    )


def _parse_manifest(value: Any) -> tuple[SourceFrameLocatorManifest | None, str]:
    if value is None:
        return None, "source_frame_manifest_required"
    if isinstance(value, SourceFrameLocatorManifest):
        return value, ""
    if isinstance(value, Mapping):
        try:
            return validate_manifest_dict(dict(value)), ""
        except (TypeError, ValueError):
            return None, "source_frame_manifest_invalid"
    return None, "source_frame_manifest_invalid"


def _source_frame_key(frame: SourceFrameLocator) -> tuple[Any, ...]:
    return (
        frame.source_id,
        frame.timebase_id,
        frame.timebase_version,
        frame.presentation_index,
        frame.pts_ticks,
    )


def _compact_seek(manifest: SourceFrameLocatorManifest | None) -> dict[str, Any]:
    if manifest is None:
        return {"count": 0, "valid_count": 0, "measurements": []}
    measurements = []
    for seek in manifest.seeks:
        landed = seek.landed_frame
        measurements.append({
            "seek_measurement_id": seek.seek_measurement_id,
            "requested_t_s": seek.requested_t_s,
            "seek_mode": seek.seek_mode,
            "signed_error_s": seek.signed_error_s,
            "abs_error_s": seek.abs_error_s,
            "tolerance_ref": seek.tolerance_ref,
            "validity": seek.validity,
            "unknown_reason": seek.unknown_reason.model_dump(mode="json") if seek.unknown_reason else None,
            "landed_frame": None if landed is None else {
                "presentation_index": landed.presentation_index,
                "pts_ticks": landed.pts_ticks,
                "normalized_t_s": landed.normalized_t_s,
                "clock_source": landed.clock_source,
            },
        })
    return {
        "count": len(measurements),
        "valid_count": sum(item["validity"] == "valid" for item in measurements),
        "measurements": measurements,
    }


def _coverage_quality(
    manifest: SourceFrameLocatorManifest | None,
    cube: CoverageCube | None,
    coverage_ids: Iterable[str],
) -> tuple[QualityCheck, dict[str, Any], dict[str, bool]]:
    ids = [str(value) for value in coverage_ids]
    issues: list[str] = []
    if cube is None:
        issues.append("coverage_cube_required")
    if not ids:
        issues.append("coverage_required")
    if len(set(ids)) != len(ids):
        issues.append("duplicate_coverage_id")

    by_id = {item.coverage_id: item for item in cube.records} if cube is not None else {}
    records = [by_id[value] for value in ids if value in by_id]
    issues.extend(f"coverage_not_found:{value}" for value in ids if value not in by_id)
    source_observations = cube.source_observations if cube is not None else {}
    manifest_frames = {_source_frame_key(frame) for frame in manifest.frames} if manifest is not None else set()
    acquisition = manifest.acquisition if manifest is not None else None
    summaries: list[dict[str, Any]] = []
    assessments: list[dict[str, Any]] = []
    fine_records: list[CoverageObservation] = []

    for record in records:
        committed = record.record_status == "committed"
        successful = committed and record.partition in {"inspected", "sampled", "measured", "indexed"}
        fine = committed and record.partition in {"inspected", "measured"}
        if fine:
            fine_records.append(record)
        if successful and record.legacy_unverified:
            issues.append("source_frame_unverified")
        if manifest is not None and (
            record.source_id != manifest.timing.source_id
            or record.timebase_id != manifest.timing.timebase_id
            or record.window.timebase_version != manifest.timing.timebase_version
        ):
            issues.append("source_identity_mismatch")

        for point in record.timestamps:
            frame = point.source_frame
            if frame is not None and manifest is not None and _source_frame_key(frame) not in manifest_frames:
                issues.append("source_frame_not_in_manifest")

        source = source_observations.get(record.coverage_id)
        if record.partition in {"inspected", "sampled"} and committed and source is None:
            issues.append("typed_source_observation_required")
        if source is not None:
            if successful and source.validity.state != "valid":
                issues.append("observation_invalid")
            actual = source.payload.acquisition
            if acquisition is not None and actual is not None:
                expected_counts = (
                    acquisition.decoded_frame_count,
                    acquisition.model_input_frame_count,
                    acquisition.semantic_success_frame_count,
                )
                actual_counts = (
                    actual.decoded_frame_count,
                    actual.model_input_frame_count,
                    actual.semantic_success_frame_count,
                )
                if expected_counts != actual_counts:
                    issues.append("acquisition_mismatch")
                expected_ref = acquisition.actual_input_manifest_ref
                if (expected_ref is None) != (actual.actual_input_manifest_ref is None) or (
                    expected_ref is not None
                    and actual.actual_input_manifest_ref is not None
                    and expected_ref.artifact_id != actual.actual_input_manifest_ref.artifact_id
                ):
                    issues.append("actual_input_manifest_mismatch")

        summaries.append({
            "coverage_id": record.coverage_id,
            "question_id": record.question_id,
            "observation_ids": list(record.observation_ids),
            "tool_invocation_id": record.tool_invocation_id,
            "source_id": record.source_id,
            "timebase_id": record.timebase_id,
            "window": record.window.model_dump(mode="json"),
            "roi": record.roi.model_dump(mode="json"),
            "method": record.method.model_dump(mode="json"),
            "partition": record.partition,
            "record_status": record.record_status,
            "semantic_status": record.semantic_status,
            "semantic_failure_code": record.semantic_failure_code,
            "measurement_validity": record.measurement_validity,
            "measurement_ids": list(record.measurement_ids),
            "modality": record.modality,
            "max_gap_s": record.max_gap_s,
            "timestamp_count": len(record.timestamps),
            "legacy_unverified": record.legacy_unverified,
            "boundary_eligible": record.boundary_eligible,
            "control": record.control.model_dump(mode="json"),
            "derivation": record.derivation,
            "revision": record.revision,
            "supersedes": list(record.supersedes),
        })
        if cube is not None and committed:
            # assess_negative also projects and appends its assessment to the cube.
            # Quality evaluation is read-only: restore both mutable projections afterwards.
            previous_partitions = cube.partitions
            previous_assessments = len(cube.negative_assessments)
            try:
                assessment = cube.assess_negative(
                    claim_id=f"clm_catalog_{record.coverage_id.removeprefix('cov_')}",
                    window=record.window,
                    question_id=record.question_id,
                    roi=record.roi,
                    modality=record.modality,
                    source_id=record.source_id,
                )
                assessments.append(assessment.model_dump(mode="json"))
            finally:
                cube.partitions = previous_partitions
                del cube.negative_assessments[previous_assessments:]

    if records and not any(
        item.record_status == "committed" and item.partition != "failed" for item in records
    ):
        issues.append("successful_coverage_required")
    issues = list(dict.fromkeys(issues))
    precise = bool(fine_records) and all(item.boundary_eligible for item in fine_records)
    strong = bool(assessments) and all(item["allowed"] for item in assessments)
    detail = {
        "ids": ids,
        "records": summaries,
        "issues": issues,
        "negative_assessments": assessments,
    }
    check = _source_check(
        SOURCE_COVERAGE,
        not issues,
        value=len(records),
        threshold=1,
        unit="records",
        note_zh=(
            f"已核对 {len(records)} 条 T069 实际覆盖记录；实际帧、有效性、语义状态与输入计数一致。"
            if not issues else f"覆盖记录未通过：{', '.join(issues)}；失败或未知不得保留为成功覆盖。"
        ),
        note_en=(
            f"Checked {len(records)} T069 actual coverage records; frames, validity, semantic state "
            "and input counts agree."
            if not issues else f"Coverage quality failed: {', '.join(issues)}; failure or unknown is not success."
        ),
    )
    return check, detail, {"precise_boundary": precise, "strong_negative": strong}


def _cost_quality(
    snapshot: Mapping[str, Any] | None,
    cost_event_ids: Iterable[str],
    cost_error: str = "",
) -> tuple[QualityCheck, dict[str, Any]]:
    event_ids = [str(value) for value in cost_event_ids if str(value)]
    issues = [cost_error] if cost_error else []
    if not event_ids and not cost_error:
        issues.append("cost_events_required")
    entries: list[Mapping[str, Any]] = []
    balance_state = "unknown"
    if snapshot is not None:
        raw_entries = snapshot.get("entries")
        if not isinstance(raw_entries, list):
            issues.append("budget_snapshot_invalid")
        else:
            entries = [
                item for item in raw_entries
                if isinstance(item, Mapping) and str(item.get("trace_event_id") or "") in event_ids
            ]
        balance_state = str(snapshot.get("balance_state") or "unknown")
    projected_ids = {str(item.get("trace_event_id") or "") for item in entries}
    issues.extend(f"cost_event_not_projected:{value}" for value in event_ids if value not in projected_ids)
    issues = list(dict.fromkeys(issues))

    usage: dict[str, int | float | None] = {}
    unknown: list[str] = []
    for dimension in DIMENSIONS:
        if not entries:
            usage[dimension] = None
            unknown.append(dimension)
            continue
        values: list[int | float] = []
        dimension_unknown = False
        for entry in entries:
            raw_usage = entry.get("usage")
            if not isinstance(raw_usage, Mapping):
                dimension_unknown = True
                continue
            value = raw_usage.get(dimension)
            if value is None or dimension in set(entry.get("unknown_dimensions") or ()):
                dimension_unknown = True
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                dimension_unknown = True
            else:
                values.append(value)
        if dimension_unknown:
            usage[dimension] = None
            unknown.append(dimension)
        else:
            usage[dimension] = sum(values)

    entry_refs = [{
        "entry_id": item.get("entry_id"),
        "trace_event_id": item.get("trace_event_id"),
        "kind": item.get("kind"),
        "capability_id": item.get("capability_id"),
        "model_profile_id": item.get("model_profile_id"),
        "prompt_version": item.get("prompt_version"),
        "unknown_dimensions": list(item.get("unknown_dimensions") or ()),
    } for item in entries]
    detail = {
        "status": "unknown" if unknown else "known",
        "usage": usage,
        "unknown_dimensions": unknown,
        "balance_state": balance_state,
        "cost_event_ids": event_ids,
        "entries": entry_refs,
        "issues": issues,
    }
    check = _source_check(
        SOURCE_COST,
        not issues,
        value=None if unknown else float(sum(usage[dimension] is not None for dimension in DIMENSIONS)),
        unit="usage",
        note_zh=(
            f"成本已按 T016 入账；未知维度 {', '.join(unknown)} 保持 null，不按 0 处理。"
            if unknown and not issues else
            "全部成本维度均有实测值。"
            if not issues else f"成本记录不完整：{', '.join(issues)}；不得伪造零成本条目。"
        ),
        note_en=(
            f"Costs are projected through T016; unknown dimensions {', '.join(unknown)} remain null, not zero."
            if unknown and not issues else
            "Every cost dimension has measured usage."
            if not issues else f"Cost accounting is incomplete: {', '.join(issues)}; zero-cost entries are not fabricated."
        ),
    )
    return check, detail


def source_quality_gate(
    *,
    stage: str,
    source_frame_manifest: SourceFrameLocatorManifest | Mapping[str, Any] | None,
    coverage_cube: CoverageCube | None,
    coverage_ids: Iterable[str] = (),
    budget_snapshot: Mapping[str, Any] | None = None,
    cost_event_ids: Iterable[str] = (),
    cost_error: str = "",
    checks: Iterable[QualityCheck] = (),
    container_hints: Mapping[str, Any] | None = None,
    model_free_text: str | None = None,
    clock: Callable[[], str] | None = None,
) -> QualityReport:
    """构建任意 BUILD stage 的实测源质量报告，不写媒体、覆盖、成本或 Artifact。

    T166 manifest 是时间/定位事实源，T069 cube 是覆盖事实源，T016 snapshot 是成本
    事实源。本函数只交叉核对并生成紧凑报告。容器 fps/duration 仅原样披露为 hint，
    绝不参与 PTS、时长、边界或否定门计算。
    """
    canonical = canonical_source_stage(stage)
    manifest, manifest_error = _parse_manifest(source_frame_manifest)
    generic: list[QualityCheck] = []
    generic.append(_source_check(
        SOURCE_FRAME_MANIFEST,
        manifest is not None,
        value=len(manifest.frames) if manifest is not None else None,
        threshold=1,
        unit="frames",
        note_zh=(
            "SourceFrameLocatorManifest 已通过 T166 跨字段校验。"
            if manifest is not None else f"缺少有效的 T166 源帧清单：{manifest_error}；只能标 legacy/unverified。"
        ),
        note_en=(
            "The SourceFrameLocatorManifest passed T166 cross-field validation."
            if manifest is not None else f"Valid T166 source frames are missing: {manifest_error}; legacy/unverified only."
        ),
    ))

    timing = manifest.timing if manifest is not None else None
    timing_ok = bool(
        timing is not None
        and timing.validity == "valid"
        and timing.origin != "legacy_unverified"
        and timing.decoded_frame_count is not None
        and timing.decoded_frame_count > 0
        and timing.measured_duration_s is not None
        and timing.measured_duration_s > 0
        and timing.first_pts_ticks is not None
        and timing.last_pts_ticks is not None
        and timing.duplicate_or_nonmonotonic_pts is False
    )
    generic.append(_source_check(
        SOURCE_TIMING,
        timing_ok,
        value=timing.measured_duration_s if timing is not None else None,
        unit="s",
        note_zh=(
            "时基来自实际 PTS 锚点、解码计数与实测区间；容器 fps/duration 未参与计算。"
            if timing_ok else "实测 timing 无效或缺失；不能由容器 fps/duration 提升为可定位时基。"
        ),
        note_en=(
            "Timing comes from actual PTS anchors, decode counts and measured intervals; container hints are excluded."
            if timing_ok else "Measured timing is invalid or missing; container FPS/duration cannot promote it."
        ),
    ))

    frames = manifest.frames if manifest is not None else []
    decoded = [frame for frame in frames if frame.decode_status == "decoded"]
    dropped = [frame for frame in frames if frame.decode_status == "dropped"]
    decode_errors = [frame for frame in frames if frame.decode_status == "decode_error"]
    unavailable = [frame for frame in frames if frame.decode_status == "unavailable"]
    synthetic = [frame for frame in frames if frame.clock_source == "synthesized_unverified"]
    measured = [frame for frame in frames if frame.clock_source in {"decoded_pts", "packet_pts", "verified_cfr"}]
    frames_ok = bool(decoded) and not synthetic and all(
        frame.normalized_t_s is not None and frame.boundary_eligible for frame in decoded
    )
    generic.append(_source_check(
        SOURCE_FRAMES,
        frames_ok,
        value=len(decoded),
        threshold=1,
        unit="frames",
        note_zh=(
            f"实测/校验定位 {len(measured)} 帧，解码 {len(decoded)} 帧，丢帧 {len(dropped)} 帧；丢帧未计为 decoded。"
            if frames_ok else "存在缺 PTS、未验证合成时钟或不可用 decoded 定位；只可按 legacy/unverified 使用。"
        ),
        note_en=(
            f"Measured/verified locators: {len(measured)}; decoded: {len(decoded)}; dropped: {len(dropped)}; "
            "dropped frames are not decoded."
            if frames_ok else "Missing PTS, synthetic clocks or invalid decoded locators require legacy/unverified handling."
        ),
    ))

    seeks = manifest.seeks if manifest is not None else []
    invalid_seeks = [seek.seek_measurement_id for seek in seeks if seek.validity != "valid"]
    generic.append(_source_check(
        SOURCE_SEEK,
        not invalid_seeks,
        value=len(seeks) - len(invalid_seeks),
        threshold=len(seeks) if seeks else None,
        unit="seeks",
        note_zh=(
            f"{len(seeks)} 次 seek 均保留 landed PTS、signed/absolute error；非零误差不伪装为 0。"
            if seeks and not invalid_seeks else
            "没有随机 seek；使用实测顺序解码，不虚构 seek 误差。"
            if not seeks else f"seek 失败或未知：{', '.join(invalid_seeks)}；未知误差保持 null。"
        ),
        note_en=(
            f"All {len(seeks)} seeks retain landed PTS and signed/absolute errors; non-zero error is not hidden."
            if seeks and not invalid_seeks else
            "No random seek was used; sequential measured decode needs no fabricated seek error."
            if not seeks else f"Seek failed or is unknown: {', '.join(invalid_seeks)}; unknown errors remain null."
        ),
    ))

    acquisition = manifest.acquisition if manifest is not None else None
    pure_decode = bool(
        canonical == "timebase" and timing is not None
        and timing.origin == "independent_decoder" and acquisition is None
    )
    acquisition_ok = pure_decode
    if acquisition is not None and timing is not None:
        acquisition_ok = (
            acquisition.decoded_frame_count == timing.decoded_frame_count
            and acquisition.model_input_frame_count <= acquisition.decoded_frame_count
            and acquisition.semantic_success_frame_count <= (
                acquisition.model_input_frame_count + acquisition.retry_model_input_frame_count
            )
        )
    generic.append(_source_check(
        SOURCE_ACQUISITION,
        acquisition_ok,
        value=acquisition.model_input_frame_count if acquisition is not None else None,
        unit="frames",
        note_zh=(
            "独立纯解码清单不含模型输入，四类模型计数标 not_applicable。"
            if pure_decode else
            "decoded / model-input / retry / semantic-success 分别记录并核对一致。"
            if acquisition_ok and acquisition is not None else
            "缺少 acquisition 或计数不一致；decoded 不得代替模型输入，semantic-success 不得超过实际输入。"
        ),
        note_en=(
            "Independent decode-only evidence has no model inputs; model counts are not_applicable."
            if pure_decode else
            "Decoded, model-input, retry and semantic-success counts are separate and consistent."
            if acquisition_ok and acquisition is not None else
            "Acquisition is missing or inconsistent; decoded is not model input and semantic success cannot exceed inputs."
        ),
    ))

    coverage_check, coverage_detail, eligibility = _coverage_quality(
        manifest, coverage_cube, coverage_ids,
    )
    generic.append(coverage_check)
    cost_check, cost_detail = _cost_quality(budget_snapshot, cost_event_ids, cost_error)
    generic.append(cost_check)
    extra = list(checks)
    if any(not isinstance(item, QualityCheck) for item in extra):
        raise TypeError("source_quality_gate 的 checks 只接受 QualityCheck")
    all_checks = [*generic, *extra]
    ok = not any(not item.ok for item in all_checks)
    legacy = (
        manifest is None
        or timing is None
        or timing.origin == "legacy_unverified"
        or bool(synthetic)
        or any(
            item["legacy_unverified"]
            and item["record_status"] == "committed"
            and item["partition"] in {"inspected", "sampled", "measured", "indexed"}
            for item in coverage_detail["records"]
        )
    )
    hints = dict(container_hints or {})
    hints["role"] = "hint_only_not_measured_localization"
    details = {
        "stage": canonical,
        "validity": "legacy_unverified" if legacy else ("valid" if ok else "invalid"),
        "source_frame_manifest_ref": (
            timing.frame_manifest_ref.model_dump(mode="json") if timing is not None else None
        ),
        "source_timing": timing.model_dump(mode="json") if timing is not None else None,
        "source_frames": {
            "locator_count": len(frames),
            "measured_or_verified_count": len(measured),
            "decoded_count": len(decoded),
            "dropped_count": len(dropped),
            "decode_error_count": len(decode_errors),
            "unavailable_count": len(unavailable),
            "synthetic_unverified_count": len(synthetic),
            "legacy_unverified": legacy,
        },
        "seek": _compact_seek(manifest),
        "acquisition": acquisition.model_dump(mode="json") if acquisition is not None else None,
        "coverage": coverage_detail,
        "eligibility": eligibility,
        "cost": cost_detail,
        "container_hints": hints,
        "compact_declared": True,
        "compact_declaration": {
            "zh": "仅保存时基、定位引用、计数、覆盖/成本投影和自由文本披露；不改写模型 Artifact。",
            "en": "Only timing, locator references, counts, coverage/cost projections and free-text disclosure are stored; model artifacts are not rewritten.",
        },
        "model_free_text": disclose_model_free_text(model_free_text),
    }
    return replace(gate([*generic, *extra], clock=clock), details=details)


__all__ = [
    "CHECK_NAMES",
    "EPS",
    "OCR_CONFIDENCE",
    "SHOT_COVERAGE",
    "SOURCE_ACQUISITION",
    "SOURCE_COST",
    "SOURCE_COVERAGE",
    "SOURCE_FRAMES",
    "SOURCE_FRAME_MANIFEST",
    "SOURCE_QUALITY_CHECK_NAMES",
    "SOURCE_SEEK",
    "SOURCE_STAGES",
    "SOURCE_TIMING",
    "TIMEBASE_DRIFT",
    "TRACK_CONTINUITY",
    "QualityCheck",
    "QualityReport",
    "canonical_source_stage",
    "check_ocr_confidence",
    "check_shot_coverage",
    "check_timebase_drift",
    "check_track_continuity",
    "disclose_model_free_text",
    "gate",
    "source_quality_gate",
    "utc_now",
]
