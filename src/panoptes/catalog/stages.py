"""BUILD 阶段的幂等键与断点续跑（033 · T023 · G2）。

**为什么要有阶段键**：BUILD 是"分阶段 + 可断点"的（时基 → 分镜 → 跟踪 → 嵌入 →
OCR → ASR）。同一段视频可能因为参数变化、上游换版本、进程被杀而重跑单个阶段。
判断"能不能跳过"不能靠时间戳或人工标记，必须由**内容 + 参数 + 上游**共同决定：

```
stage_key = sha256(content_hash, stage, stage_version, params_hash, upstream_hash)[:16]
```

**跳过/重跑的唯一口径**（`should_run`）：

| 记录状态 | 键相同 | 键不同 | 行为 |
|---|---|---|---|
| 无记录 | — | — | 跑（首次） |
| `ready` | ✅ | | **跳过**（幂等，省钱） |
| `ready` | | ✅ | 重跑（内容/参数/上游变了） |
| `failed` | 任意 | | 重跑（失败允许重试，失败不能伪装完成） |
| `stale` | 任意 | | 重跑（上游明确失效） |
| `building` | 任意 | | 重跑（上次没跑完：进程被杀/超时，不能当完成） |

三条纪律：

1. **失败必须落 `failed` + `error`**：`run_stage` 捕获异常后返回 failed 记录，
   **绝不**返回 ready；质量门不达标同样落 failed，错误里带门名；
2. **不执行真实 stage**：本模块是纯内存框架，`run_stage` 只调用调用方传入的函数，
   不碰 ffmpeg/模型；持久化在 `store.py`；
3. **崩溃可见**：`run_stage` 在调用函数**之前**先产出 `building` 记录并经
   `on_start` 交给调用方落盘（`CatalogStore.run_stage` 会写），所以进程被杀时
   磁盘上留的是 `building` 而不是旧的 `ready`，下次启动必然重跑。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Iterable, Mapping

from .quality import (
    QualityCheck,
    QualityReport,
    gate as quality_gate,
    source_quality_gate,
    utc_now,
)
from ..agent.session.budget import BudgetError, BudgetLedger
from ..evidence.coverage import CoverageCube
from ..media.source_frames import SourceFrameLocatorManifest

#: 幂等键长度（sha256 前 16 位十六进制）。
STAGE_KEY_LEN = 16
#: 键的域分隔前缀：换算法时旧键必然失效，不会与新键撞车。
STAGE_KEY_DOMAIN = "panoptes.catalog.stage_key/v1"

Clock = Callable[[], str]
#: 质量门回调：接收 stage 产物，产出检查项（任一失败即整段 failed）。
GateFn = Callable[[Any], Iterable[QualityCheck]]


class StageStatus(str, Enum):
    """阶段状态。字符串枚举，便于直接落 JSON。"""

    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"
    STALE = "stale"


def _component(label: str, value: Any, *, required: bool = False) -> str:
    """把键的一个分量归一成字符串；只接受 str/int，避免 dict 的插入顺序污染键。"""
    if isinstance(value, bool):
        raise TypeError(f"{label} 不能是 bool")
    if isinstance(value, (str, int)):
        text = str(value).strip()
    elif value is None:
        text = ""
    else:
        raise TypeError(f"{label} 必须是字符串或整数，收到 {type(value).__name__}")
    if required and not text:
        raise ValueError(f"{label} 不能为空")
    return text


def stage_key(content_hash: Any, stage: Any, stage_version: Any = "1",
              params_hash: Any = "", upstream_hash: Any = "") -> str:
    """阶段幂等键 = `sha256(content_hash, stage, stage_version, params_hash, upstream_hash)[:16]`。

    用 JSON 规范化载荷而不是用 `|` 拼接：任何分量里出现分隔符都不会造成歧义
    （`("a|b", "c")` 与 `("a", "b|c")` 必须是不同的键）。
    """
    payload = {
        "v": STAGE_KEY_DOMAIN,
        "content_hash": _component("content_hash", content_hash, required=True),
        "stage": _component("stage", stage, required=True),
        "stage_version": _component("stage_version", stage_version),
        "params_hash": _component("params_hash", params_hash),
        "upstream_hash": _component("upstream_hash", upstream_hash),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:STAGE_KEY_LEN]


def coerce_status(value: Any) -> StageStatus:
    """宽松地把字符串/枚举转成 `StageStatus`；未知值抛 `ValueError`（不猜）。"""
    if isinstance(value, StageStatus):
        return value
    try:
        return StageStatus(str(value))
    except ValueError as exc:
        allowed = "/".join(item.value for item in StageStatus)
        raise ValueError(f"未知 stage 状态 {value!r}（允许：{allowed}）") from exc


@dataclass(frozen=True)
class StageRecord:
    """一个阶段的持久化记录。不可变；更新用 `dataclasses.replace`。

    - `error`：失败原因（原始技术文本，允许英文），**failed 必须非空**（由 store 校验）；
    - `quality`：该次运行的质量报告（`QualityReport.to_dict()`）；没有跑门就是 `None`；
    - `meta`：调用方自留的 JSON 安全小字段（不要塞大对象/二进制）；
    - 视为只读容器，`to_dict()` 返回副本。
    """

    stage: str
    key: str = ""
    version: str = ""
    status: StageStatus = StageStatus.BUILDING
    error: str = ""
    attempts: int = 0
    started_at: str = ""
    finished_at: str = ""
    stale_reason: str = ""
    quality: Mapping[str, Any] | None = None
    meta: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not str(self.stage or "").strip():
            raise ValueError("StageRecord 必须有 stage")
        if not isinstance(self.status, StageStatus):
            object.__setattr__(self, "status", coerce_status(self.status))
        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int) or self.attempts < 0:
            raise ValueError(f"attempts 必须是非负整数，收到 {self.attempts!r}")
        if self.quality is not None and not isinstance(self.quality, Mapping):
            raise TypeError("quality 必须是映射或 None")
        if not isinstance(self.meta, Mapping):
            raise TypeError("meta 必须是映射")

    @property
    def ok(self) -> bool:
        """该阶段当前是否可被下游使用（只有 `ready` 算）。"""
        return self.status is StageStatus.READY

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "key": self.key,
            "version": self.version,
            "status": self.status.value,
            "error": self.error,
            "attempts": self.attempts,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "stale_reason": self.stale_reason,
            "quality": dict(self.quality) if self.quality is not None else None,
            "meta": dict(self.meta),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "StageRecord":
        """从 JSON 记录还原；未知字段忽略（向前兼容），已知字段非法则报错。"""
        if not isinstance(data, Mapping):
            raise ValueError(f"stage 记录必须是对象，收到 {type(data).__name__}")
        quality = data.get("quality")
        if quality is not None and not isinstance(quality, Mapping):
            raise ValueError("quality 必须是对象或 null")
        meta = data.get("meta") or {}
        if not isinstance(meta, Mapping):
            raise ValueError("meta 必须是对象")
        attempts = data.get("attempts") or 0
        if isinstance(attempts, bool) or not isinstance(attempts, int):
            raise ValueError(f"attempts 必须是非负整数，收到 {attempts!r}")
        return cls(
            stage=str(data.get("stage") or "").strip(),
            key=str(data.get("key") or ""),
            version=str(data.get("version") or ""),
            status=coerce_status(data.get("status") or StageStatus.BUILDING.value),
            error=str(data.get("error") or ""),
            attempts=attempts,
            started_at=str(data.get("started_at") or ""),
            finished_at=str(data.get("finished_at") or ""),
            stale_reason=str(data.get("stale_reason") or ""),
            quality=dict(quality) if quality is not None else None,
            meta=dict(meta),
        )


def should_run(record: StageRecord | None, key: str) -> bool:
    """这条记录要不要重跑（`key` 是本次算出的阶段键）。

    - 没有记录 → 跑；
    - 键不同 → 跑（内容/参数/上游变了，旧产物不再可信）；
    - `ready` 且键相同 → **跳过**（幂等）；
    - `failed` → 跑（允许重试）；
    - `stale` → 跑（显式失效）；
    - `building` → 跑（上次没跑完，不能当完成）。
    """
    if record is None:
        return True
    if not key:
        raise ValueError("key 不能为空：没有幂等键就无法判断能否跳过")
    if record.key != str(key):
        return True
    return record.status is not StageStatus.READY


@dataclass(frozen=True)
class StageRun:
    """一次 `run_stage` 的结果。

    - `skipped=True` 表示命中幂等（上次已 `ready` 且键相同），此时 `value=None`，
      产物要从磁盘/记录里读，不从内存猜；
    - 失败时 `value=None`（不让调用方误用失败产物），原因在 `record.error`。
    """

    record: StageRecord
    skipped: bool = False
    value: Any = None

    @property
    def ok(self) -> bool:
        return self.record.status is StageStatus.READY

    @property
    def error(self) -> str:
        return self.record.error


@dataclass(frozen=True)
class SourceStageResult:
    """043 T090 provider result for measured source-quality projection.

    The provider still owns its model/algorithm Artifact.  This object only hands the
    existing stage runner references to the three authoritative fact sources:

    - T166 ``source_frame_manifest`` for raw PTS/timing/seek and acquisition;
    - T069 ``coverage_cube`` + ``coverage_ids`` for actual typed coverage;
    - T016 ``budget_ledger`` + 041 ``cost_events`` for actual/unknown usage.

    ``output`` is returned in memory exactly like a normal ``run_stage`` value.  No
    ArtifactStore is touched.  ``checkpoint`` and ``model_free_text`` are compact stage
    metadata, not a replacement model artifact.
    """

    output: Any = None
    source_frame_manifest: SourceFrameLocatorManifest | Mapping[str, Any] | None = None
    coverage_cube: CoverageCube | None = None
    coverage_ids: tuple[str, ...] = ()
    budget_ledger: BudgetLedger | None = None
    cost_events: tuple[Mapping[str, Any], ...] = ()
    checks: tuple[QualityCheck, ...] = ()
    container_hints: Mapping[str, Any] = field(default_factory=dict)
    model_free_text: str | None = None
    checkpoint: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "coverage_ids", tuple(str(value) for value in self.coverage_ids))
        object.__setattr__(self, "cost_events", tuple(self.cost_events))
        object.__setattr__(self, "checks", tuple(self.checks))
        if not isinstance(self.container_hints, Mapping):
            raise TypeError("container_hints 必须是映射")
        if not isinstance(self.checkpoint, Mapping):
            raise TypeError("checkpoint 必须是映射")


def _json_copy(value: Any) -> Any:
    """Copy compact metadata and reject NaN/non-JSON values before CatalogStore writes."""
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _source_cost_events(
    result: SourceStageResult,
) -> tuple[Mapping[str, Any] | None, tuple[str, ...], str]:
    """Project actual 041 costs even when a later source-quality gate fails."""
    event_ids = tuple(
        str(event.get("event_id") or "")
        for event in result.cost_events
        if isinstance(event, Mapping) and str(event.get("event_id") or "")
    )
    if not result.cost_events:
        snapshot = result.budget_ledger.snapshot() if result.budget_ledger is not None else None
        return snapshot, event_ids, "cost_events_required"
    if result.budget_ledger is None:
        return None, event_ids, "budget_ledger_required"
    error = ""
    try:
        result.budget_ledger.consume_trace_events(list(result.cost_events))
    except BudgetError as exc:
        # The ledger rejects an invalid event atomically.  Keep any earlier real costs
        # and expose the exact domain code rather than inventing a zero-cost entry.
        error = exc.code
    return result.budget_ledger.snapshot(), event_ids, error


def _finish_source_stage(
    building: StageRecord,
    result: SourceStageResult,
    *,
    gate: GateFn | None,
    clock: Clock,
) -> StageRun:
    snapshot, event_ids, cost_error = _source_cost_events(result)
    checks = list(result.checks)
    if gate is not None:
        checks.extend(gate(result.output))
    report: QualityReport = source_quality_gate(
        stage=building.stage,
        source_frame_manifest=result.source_frame_manifest,
        coverage_cube=result.coverage_cube,
        coverage_ids=result.coverage_ids,
        budget_snapshot=snapshot,
        cost_event_ids=event_ids,
        cost_error=cost_error,
        checks=checks,
        container_hints=result.container_hints,
        model_free_text=result.model_free_text,
        clock=clock,
    )
    payload = report.to_dict()
    meta = dict(building.meta)
    meta.update({
        "source_frame_manifest_ref": payload["source_frame_manifest_ref"],
        "coverage_ids": list(result.coverage_ids),
        "cost": payload["cost"],
        "compact_declared": True,
        "compact_declaration": payload["compact_declaration"],
        "model_free_text": payload["model_free_text"],
        "checkpoint": _json_copy(result.checkpoint),
        "artifact_write": "not_performed_by_source_stage",
    })
    # Prove the entire compact record is persistable before returning READY.  This does
    # not serialize pixels, model output or a second Artifact; it is only stage metadata.
    _json_copy({"quality": payload, "meta": meta})
    if not report.ok:
        failed = replace(
            building,
            status=StageStatus.FAILED,
            finished_at=clock(),
            error=f"quality_gate_failed: {', '.join(report.failed) or 'no_checks'}",
            quality=payload,
            meta=meta,
        )
        return StageRun(record=failed, value=None)
    ready = replace(
        building,
        status=StageStatus.READY,
        finished_at=clock(),
        quality=payload,
        meta=meta,
    )
    return StageRun(record=ready, value=result.output)


def run_stage(
    record: StageRecord | None,
    key: str,
    fn: Callable[[], Any],
    *,
    stage: str = "",
    version: str = "",
    gate: GateFn | None = None,
    clock: Clock | None = None,
    on_start: Callable[[StageRecord], None] | None = None,
) -> StageRun:
    """跑一个阶段（纯内存；持久化由调用方负责）。

    参数：
    - `record`：上次的记录（没有就 `None`）；
    - `key`：本次算出的阶段键（空键直接报错，否则幂等无从判断）；
    - `fn`：真正干活的函数；普通返回值只在内存里交给 `StageRun.value`。返回
      `SourceStageResult` 时，额外核对 T166/T069/T016 并写紧凑源质量报告；
    - `gate`：可选，接收 `fn()` 返回值并产出质量检查项；**任一失败即整段 failed**；
    - `clock`：可注入的时间源（测试确定化用）；
    - `on_start`：在调用 `fn` **之前**收到 `building` 记录（store 用它先落盘，
      进程被杀时磁盘上是 building，不是旧的 ready）。

    语义：
    - 命中幂等 → `StageRun(skipped=True)`，`fn` 不会被调用；
    - `fn` 抛异常 → 落 `failed` + `error="<异常类型>: <消息>"`，**不落 ready**；
    - 质量门失败 → 落 `failed` + `error="quality_gate_failed: <门名>"`，保留质量报告；
    - `on_start` 抛异常时**不会**执行 `fn`（持久化失败就不该继续干）。
    """
    if not isinstance(key, str) or not key.strip():
        raise ValueError("run_stage 需要非空的阶段键")
    name = str((record.stage if record is not None else "") or stage or "").strip()
    if not name:
        raise ValueError("run_stage 需要 stage 名称（记录里或参数里）")
    clock = clock or utc_now
    if record is not None and not should_run(record, key):
        return StageRun(record=record, skipped=True)

    attempts = (record.attempts if record is not None else 0) + 1
    version = str(version or (record.version if record is not None else ""))
    building = StageRecord(
        stage=name,
        key=key,
        version=version,
        status=StageStatus.BUILDING,
        attempts=attempts,
        started_at=clock(),
        # 重跑时保留调用方自留的小字段；不复用 error/quality（上一轮结论已失效）。
        meta=dict(record.meta) if record is not None else {},
    )
    if on_start is not None:
        on_start(building)

    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 - 失败要落记录，不能让 BUILD 静默成功
        failed = replace(
            building,
            status=StageStatus.FAILED,
            finished_at=clock(),
            error=f"{type(exc).__name__}: {exc}",
        )
        return StageRun(record=failed, value=None)

    if isinstance(value, SourceStageResult):
        # T090 is additive: ordinary artifact callables keep the legacy path below.
        return _finish_source_stage(building, value, gate=gate, clock=clock)

    if gate is not None:
        checks = list(gate(value))
        report = quality_gate(checks, clock=clock)
        if not report.ok:
            failed = replace(
                building,
                status=StageStatus.FAILED,
                finished_at=clock(),
                error=f"quality_gate_failed: {', '.join(report.failed) or 'no_checks'}",
                quality=report.to_dict(),
            )
            return StageRun(record=failed, value=None)
        ready = replace(building, status=StageStatus.READY, finished_at=clock(),
                        quality=report.to_dict())
        return StageRun(record=ready, value=value)

    ready = replace(building, status=StageStatus.READY, finished_at=clock())
    return StageRun(record=ready, value=value)


AUDIO_AVAILABILITY_STATES: tuple[str, str, str] = (
    "audio_present",
    "audio_absent",
    "asr_unavailable",
)


def annotate_audio_availability(
    meta: Mapping[str, Any] | None,
    *,
    has_audio: bool,
    asr_available: bool = True,
) -> dict[str, Any]:
    """059 T023: Enforce explicit three-state audio declaration on L0/L2 catalog stage metadata."""
    out = dict(meta or {})
    if not has_audio:
        state = "audio_absent"
    elif asr_available:
        state = "audio_present"
    else:
        state = "asr_unavailable"
    out["audio_state"] = state
    return out


__all__ = [
    "AUDIO_AVAILABILITY_STATES",
    "Clock",
    "GateFn",
    "STAGE_KEY_DOMAIN",
    "STAGE_KEY_LEN",
    "StageRecord",
    "StageRun",
    "StageStatus",
    "SourceStageResult",
    "annotate_audio_availability",
    "coerce_status",
    "run_stage",
    "should_run",
    "stage_key",
    "utc_now",
]
