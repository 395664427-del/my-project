"""生产类平台工具（T150 第二批）：建索引 / 单阶段 / 整段管线（含确认）。

三件事的共同点：**它们都会改变平台状态**（写索引、写目录、建任务），所以每张卡
必须声明权限与代价，并且**不能由模型单方面决定花钱**。

| 工具 | 权限 | 说明 |
|---|---|---|
| `build_index` | write | 只对当前用户自己的视频建时间索引；幂等（已 ready 直接 skipped） |
| `run_stage` | write | 跑单个 BUILD 阶段（时基/分镜/检测/OCR/ASR/嵌入）；重阶段需显式 `heavy=true` |
| `run_pipeline` | spend | 两步：先 `plan`（只读，返回代价与确认要求），用户下一轮明确确认后才提交 |

`run_pipeline` 的确认是**服务端闸门**，不是提示词礼貌：

1. 计划落盘时记录 `conversation_id`、`user_text_hash`、`created_at`；
2. 确认时必须满足：同一会话、用户本轮原话命中确认词、**不是**计划那一轮的原话
   （防止模型在同一轮里自问自答）、计划未过期（30 分钟）、未被提交过；
3. 任何一条不满足就拒绝提交，并说明缺哪一条。

诚实边界：预算/代价是启发式估算（`pipeline_tool` 口径），不是报价；单阶段失败会
落 `failed` 记录，不会重写成 ready；索引/阶段产物只在用户自己的租户+账号内可见。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from ...platform import modelconfig, repo, tasks
from . import pipeline_tool

#: 单阶段可选的阶段名（BUILD 目录里的真实 stage）。
STAGES: dict[str, str] = {
    "timebase": "时基/可变帧率体检",
    "shots": "分镜（镜头切分）",
    "detect": "检测 + 跟踪",
    "ocr": "画面文字（OCR）",
    "asr": "语音转写（词/段时间戳） / Speech transcription (word/segment timestamps)",
    "embed": "嵌入/检索索引",
}

#: 重阶段：会跑整段视频，默认必须先显式 opt-in。
HEAVY_STAGES: frozenset[str] = frozenset({"detect", "ocr", "asr", "embed"})

#: 工具内同步跑重阶段的时长上限（再长请走 run_pipeline 的任务队列）。
HEAVY_MAX_DURATION_S = 600.0

#: 计划的存活时间（秒）；过期必须重新规划，不能拿旧计划提交。
PLAN_TTL_S = 1800

#: 计划 id 形状（文件名安全，且能一眼看出不是任务 id）。
PLAN_ID_RE = re.compile(r"^pl_[a-z0-9]{8,32}$")

#: 用户"明确同意执行"的原话词表（中英各一组）。
_CONFIRM_ZH = ("确认", "确定", "执行", "开始", "同意", "批准", "跑吧", "可以", "没问题", "就这样")
_CONFIRM_EN = ("confirm", "confirmed", "approve", "approved", "go ahead", "proceed",
               "run it", "yes", "ok", "okay")


def _msg(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _fail(reason: str, zh: str, en: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "reason": reason, "message": _msg(zh, en), **extra}


def _text_hash(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]


def _var_dir(settings: Any) -> Path:
    return Path(str(getattr(settings, "var_dir", "var") or "var"))


def media_path(settings: Any, video: Mapping[str, Any]) -> Path | None:
    """把视频行解析成本机文件；不存在就返回 None（不猜路径）。"""
    rel = str(video.get("rel_path") or "")
    if not rel:
        return None
    path = _var_dir(settings) / rel
    return path if path.is_file() else None


# -- T059: actual cost adapters for T017/T022 ------------------------------

def _optional_count(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None


def _decoded_from_artifact(name: str, value: Any) -> int | None:
    """Read only actual stage counters; never infer decode from duration × fps."""
    if not isinstance(value, Mapping):
        return None
    if name == "timebase":
        return _optional_count(value.get("n_frames"))
    coverage = value.get("coverage") if isinstance(value.get("coverage"), Mapping) else {}
    if name in {"detect", "ocr"}:
        return _optional_count(coverage.get("processed_frames"))
    if name == "embed":
        return _optional_count(value.get("indexed_frames"))
    if name == "asr":
        # Audio decoding has no video-frame count; audio seconds are reported
        # separately in speech_cost and must not be converted into frames.
        return 0
    return None


def _artifact_storage(artifacts: Any, name: str, *, skipped: bool) -> int | None:
    # A true cache hit writes no new artifact; current on-disk footprint is not a
    # new storage cost.  Otherwise count only the artifact that actually exists.
    if skipped:
        return 0
    try:
        path = artifacts.path(name)
        return int(path.stat().st_size) if path.is_file() else None
    except (OSError, ValueError):
        return None


def _stage_cost_entry(run: Any, artifacts: Any, name: str,
                      cpu_started: float, wall_started: float) -> dict[str, Any]:
    from .. import agent_runtime as cost

    skipped = bool(getattr(run, "skipped", False))
    return cost.local_cost_entry(
        kind="local_compute",
        capability_id=f"build.{name}",
        cpu_s=max(0.0, time.process_time() - cpu_started),
        wall_s=max(0.0, time.monotonic() - wall_started),
        decoded_frames=0 if skipped else _decoded_from_artifact(name, getattr(run, "value", None)),
        storage_bytes=_artifact_storage(artifacts, name, skipped=skipped),
    )


def _unmeasured_stage_cost(name: str, cpu_started: float, wall_started: float) -> dict[str, Any]:
    from .. import agent_runtime as cost

    return cost.local_cost_entry(
        kind="local_compute",
        capability_id=f"build.{name}",
        cpu_s=max(0.0, time.process_time() - cpu_started),
        wall_s=max(0.0, time.monotonic() - wall_started),
        decoded_frames=None,
        storage_bytes=None,
    )


def _index_cost_entry(result: Mapping[str, Any], cpu_started: float, wall_started: float) -> dict[str, Any]:
    from .. import agent_runtime as cost

    status = str(result.get("status") or "")
    skipped = status == "skipped"
    return cost.local_cost_entry(
        kind="local_compute",
        capability_id="build.index",
        cpu_s=max(0.0, time.process_time() - cpu_started),
        wall_s=max(0.0, time.monotonic() - wall_started),
        decoded_frames=0 if skipped else _optional_count(result.get("scanned_samples")),
        # The segment service currently reports actual decoded samples but not a
        # byte-write total.  Unknown storage must not become a local zero.
        storage_bytes=0 if skipped else _optional_count(result.get("storage_bytes")),
    )


def compound_execution_outcome(
    payload: Mapping[str, Any],
    *,
    capability_id: str,
    cpu_s: float,
    wall_s: float,
    model_kind: str = "indirect_model",
    unknown_if_unreported: bool = False,
) -> Any:
    """Normalize one real compound-step result into T017 ``ExecutionOutcome``.

    T022 supplies ``parent_invocation_id`` on the child PlanRequest/041 events;
    this function deliberately does not accept or fake that association.  Model
    entries default to ``indirect_model`` because compound steps are nested.
    Deterministic steps emit only measured local dimensions and explicit zero
    model/token usage.  Existing per-stage ``cost_entries`` are preserved.
    """
    from .. import agent_runtime as cost
    from ..session.invocation import ExecutionOutcome

    if model_kind not in {"direct_model", "indirect_model"}:
        raise ValueError("model_kind must be direct_model or indirect_model")
    data = dict(payload or {})
    supplied = data.get("cost_entries")
    entries: list[dict[str, Any]] = []
    model_facts = any(key in data for key in (
        "model_calls", "input_tokens", "output_tokens", "model_profile_id",
    ))
    if isinstance(supplied, list) and supplied:
        entries.extend(dict(item) for item in supplied if isinstance(item, Mapping))
    elif not unknown_if_unreported or model_facts:
        calls = _optional_count(data.get("model_calls"))
        model_attempted = model_facts and (calls is None or calls > 0)
        if model_attempted:
            entries.append(cost.cost_entry(
                kind=model_kind,
                capability_id=capability_id,
                model_calls=calls,
                input_tokens=cost._result_tokens(data, "input_tokens"),
                output_tokens=cost._result_tokens(data, "output_tokens"),
                cpu_s=max(0.0, float(cpu_s)),
                wall_s=max(0.0, float(wall_s)),
                decoded_frames=_optional_count(data.get("decoded_frames")),
                storage_bytes=_optional_count(data.get("storage_bytes")),
                model_profile_id=(str(data.get("model_profile_id") or data.get("model") or "") or None),
                prompt_version=(str(data.get("prompt_version") or "") or None),
            ))
        else:
            entries.append(cost.local_cost_entry(
                kind="local_compute",
                capability_id=capability_id,
                cpu_s=max(0.0, float(cpu_s)),
                wall_s=max(0.0, float(wall_s)),
                decoded_frames=_optional_count(data.get("decoded_frames")),
                storage_bytes=_optional_count(data.get("storage_bytes")),
            ))
    clean = dict(data)
    clean.pop("cost_entries", None)
    observations = tuple(clean.pop("observations", ()) or ())
    coverage_delta = tuple(clean.pop("coverage_delta", ()) or ())
    return ExecutionOutcome(
        observations=observations,
        coverage_delta=coverage_delta,
        cost_entries=tuple(entries),
        result=clean,
    )


_COMPLETION_STATUSES = frozenset({"succeeded", "complete", "completed", "ready", "done", "ok"})


def _validated_completion(
    payload: Mapping[str, Any],
    *,
    root: str | Path,
    tenant_id: str,
    user_id: str,
) -> tuple[dict[str, Any], str | None]:
    """Validate completed step artifacts through the existing T055 delivery gate.

    No local path is returned to the model.  Only authorized artifact references,
    delivery projections and typed Observations enter the ordinary T017 outcome.
    """
    from ..session.delivery import ArtifactRecord, DeliveryValidator, LocalArtifactResolver
    from ..session.contracts import LocalizedText
    from ..session.state import ArtifactRef, DeliveryItem, DeliveryValidation

    data = dict(payload)

    def rejected(code: str) -> tuple[dict[str, Any], str]:
        # A non-terminal step or invalid delivery cannot contribute the provider's
        # successful observations/coverage.  Failed delivery metadata remains as
        # an audit receipt; raw object keys never cross the model boundary.
        data["observations"] = []
        data["coverage_delta"] = []
        data["artifacts"] = []
        return data, code

    status = str(data.get("status") or "").strip().lower()
    if status not in _COMPLETION_STATUSES:
        return rejected("compound_step_incomplete")
    supplied = data.get("artifacts")
    if not isinstance(supplied, list) or not supplied:
        return rejected("compound_artifact_required")

    checked_at = datetime.now(UTC)
    records: list[ArtifactRecord] = []
    references: list[ArtifactRef] = []
    pending: list[DeliveryItem] = []
    for value in supplied:
        if not isinstance(value, Mapping):
            return rejected("compound_artifact_invalid")
        try:
            artifact_id = str(value["artifact_id"])
            object_key = str(value["object_key"])
            kind = str(value["kind"])
            content_type = str(value["content_type"])
            digest = str(value["sha256"]).lower()
            size = int(value["size_bytes"])
            download_ref = str(value["download_ref"])
            record = ArtifactRecord(
                artifact_id=artifact_id,
                tenant_id=tenant_id,
                user_id=user_id,
                kind=kind,
                object_key=object_key,
                sha256=digest,
                content_type=content_type,
                size_bytes=size,
                download_ref=download_ref,
                # These are delivery-registration times, not media/evidence times.
                created_at=checked_at,
                updated_at=checked_at,
            )
            reference = ArtifactRef(
                artifact_id=artifact_id,
                kind=kind,
                sha256=digest,
                content_type=content_type,
                size_bytes=size,
                download_ref=download_ref,
            )
        except (KeyError, TypeError, ValueError):
            return rejected("compound_artifact_invalid")
        records.append(record)
        references.append(reference)
        delivery_id = "del_" + hashlib.sha256(artifact_id.encode()).hexdigest()[:24]
        pending.append(DeliveryItem(
            delivery_id=delivery_id,
            kind=reference.kind,  # DeliveryValidator checks the canonical kind below.
            requirement="required",
            title=LocalizedText(zh="复合步骤产物", en="Compound step artifact"),
            status="validating",
            requested_claim_ids=(),
            artifact_refs=(reference,),
            validation=DeliveryValidation(
                exists=True,
                schema_valid=True,
                content_valid=True,
                references_valid=True,
                bilingual_valid=True,
                checked_at=checked_at,
                error_codes=(),
            ),
            missing_reason=None,
            alternatives=(),
            created_at=checked_at,
            updated_at=checked_at,
        ))

    validator = DeliveryValidator(root=root, resolver=LocalArtifactResolver(records))
    deliveries = [
        validator.validate_item(
            item,
            tenant_id=tenant_id,
            user_id=user_id,
            checked_at=checked_at,
        )
        for item in pending
    ]
    data["artifacts"] = [item.model_dump(mode="json") for item in references]
    data["deliveries"] = [item.model_dump(mode="json") for item in deliveries]
    if any(item.status != "delivered" for item in deliveries):
        return rejected("compound_artifact_invalid")

    observations = list(data.get("observations") or [])
    for reference, delivery in zip(references, deliveries, strict=True):
        observation_id = "obs_artifact_" + hashlib.sha256(
            reference.artifact_id.encode(),
        ).hexdigest()[:24]
        observations.append({
            "evidence": {
                "kind": "observation",
                "id": observation_id,
                "content_hash": "sha256:" + reference.sha256,
            },
            "observation_type": "tool_output",
            "source_id": str(data.get("source_id") or data.get("video_id") or reference.artifact_id),
            "content_hash": "sha256:" + reference.sha256,
            "validity": "valid",
            # File integrity is not a semantic/media-quality assertion.
            "semantic_status": "not_applicable",
            "typed_payload": {
                "summary": {
                    "zh": "真实完成产物已通过存在性、类型、归属与完整性校验。",
                    "en": "The real artifact passed existence, type, ownership and integrity validation.",
                },
                "delivery_id": delivery.delivery_id,
                "artifact_kind": reference.kind,
            },
            "artifact_refs": [{"kind": "artifact", "id": reference.artifact_id}],
        })
    data["observations"] = observations
    return data, None


def register_compound_tools(
    invocations: Any,
    executor: Any,
    *,
    step_handlers: Mapping[str, Any],
    artifact_root: str | Path,
    parent_input_schemas: Mapping[str, Mapping[str, Any]] | None = None,
    permission: str | None = None,
) -> dict[str, Any]:
    """Register the five existing production families on one T017/T022 runtime.

    ``step_handlers`` contains the real provider adapters; registration itself does
    not run media, submit tasks, choose tools or create plans.  Every handler must
    return a terminal result with real artifacts when used in this production mode.
    The returned descriptors are installed atomically into the existing wrapper.
    """
    from ..session.compound import generic_compound_descriptors
    from ..session.invocation import ToolDescriptor

    if executor.invocations is not invocations:
        raise ValueError("compound executor and invocation wrapper must match")
    declarations = generic_compound_descriptors()
    expected = {
        capability_id
        for declaration in declarations
        for capability_id in (
            declaration.capability_id,
            *declaration.step_capability_ids,
        )
    }
    required_handlers = expected - {item.capability_id for item in declarations}
    if set(step_handlers) != required_handlers:
        missing = sorted(required_handlers - set(step_handlers))
        extra = sorted(set(step_handlers) - required_handlers)
        raise ValueError(f"compound step handlers mismatch: missing={missing}, extra={extra}")
    if set(step_handlers) & set(invocations.tools) or any(
        item.capability_id in invocations.tools for item in declarations
    ):
        raise ValueError("compound capability already registered")

    schemas = dict(parent_input_schemas or {})
    ranks = {"read": 0, "spend": 1, "write": 2}
    children: dict[str, Any] = {}
    highest = 0
    for declaration in declarations:
        for capability_id in declaration.step_capability_ids:
            supplied = step_handlers[capability_id]
            if isinstance(supplied, ToolDescriptor):
                base = supplied
                child_permission = base.permission
                child = compound_step_descriptor(
                    capability_id,
                    base.handler,
                    capability_version=base.capability_version,
                    provider_id=base.provider_id,
                    provider_version=base.provider_version,
                    input_schema=base.input_schema,
                    permission=child_permission,
                    require_completion=True,
                    artifact_root=artifact_root,
                    tenant_id=invocations.tenant_id,
                    user_id=invocations.user_id,
                )
            else:
                child_permission = "read"
                child = compound_step_descriptor(
                    capability_id,
                    supplied,
                    permission=child_permission,
                    require_completion=True,
                    artifact_root=artifact_root,
                    tenant_id=invocations.tenant_id,
                    user_id=invocations.user_id,
                )
            children[capability_id] = child
            highest = max(highest, ranks[child_permission])
    parent_permission = permission or tuple(ranks)[highest]
    if parent_permission not in ranks or ranks[parent_permission] < highest:
        raise ValueError("compound parent permission must cover every child")

    registered: dict[str, Any] = {}
    for declaration in declarations:
        declared = replace(
            declaration,
            input_schema=schemas.get(
                declaration.capability_id,
                {"type": "object", "additionalProperties": True},
            ),
            permission=parent_permission,
        )
        registered[declaration.capability_id] = executor.as_tool_descriptor(declared)
        registered.update({
            capability_id: children[capability_id]
            for capability_id in declaration.step_capability_ids
        })
    invocations.tools.update(registered)
    return registered


def compound_step_descriptor(
    capability_id: str,
    handler: Any,
    *,
    capability_version: str = "1.0.0",
    provider_id: str = "panoptes.compound",
    provider_version: str = "1.0.0",
    input_schema: Mapping[str, Any] | None = None,
    permission: str = "read",
    model_kind: str = "indirect_model",
    require_completion: bool = False,
    artifact_root: str | Path | None = None,
    tenant_id: str = "",
    user_id: str = "",
) -> Any:
    """Wrap an existing compound step without choosing or adding an execution path.

    P0–P6/statistics/monitoring/superpod/film registrations are completed by
    T061.  This is their common cost/failure adapter: failures raise
    ``ToolExecutionError`` with the same outcome so actual costs survive; late
    handling remains exclusively in T017/041.
    """
    from ..session.invocation import ToolDescriptor, ToolExecutionError

    def invoke(arguments: dict[str, Any]):
        cpu_started = time.process_time()
        wall_started = time.monotonic()
        try:
            payload = handler(dict(arguments or {}))
            if not isinstance(payload, Mapping):
                payload = {"ok": False, "reason": "invalid_tool_result"}
        except Exception as exc:
            payload = {
                "ok": False,
                "reason": "tool_execution_failed",
                "detail": type(exc).__name__,
                # Provider progress is no longer knowable at this boundary.
                "model_calls": None,
                "input_tokens": None,
                "output_tokens": None,
            }
        completion_error = None
        if require_completion and payload.get("ok") is not False:
            if artifact_root is None or not tenant_id or not user_id:
                completion_error = "compound_artifact_context_required"
            else:
                payload, completion_error = _validated_completion(
                    payload,
                    root=artifact_root,
                    tenant_id=tenant_id,
                    user_id=user_id,
                )
        outcome = compound_execution_outcome(
            payload,
            capability_id=capability_id,
            cpu_s=max(0.0, time.process_time() - cpu_started),
            wall_s=max(0.0, time.monotonic() - wall_started),
            model_kind=model_kind,
            unknown_if_unreported=require_completion,
        )
        failed = completion_error is not None or bool(payload.get("error")) or payload.get("ok") is False
        if failed:
            code = completion_error or str(
                payload.get("error") or payload.get("reason") or "tool_execution_failed",
            )
            raise ToolExecutionError(code, outcome=outcome)
        return outcome

    return ToolDescriptor(
        capability_id=capability_id,
        capability_version=capability_version,
        provider_id=provider_id,
        provider_version=provider_version,
        input_schema=dict(input_schema or {"type": "object", "additionalProperties": True}),
        handler=invoke,
        permission=permission,
    )


# -- build_index ---------------------------------------------------------

def build_index(db: Any, settings: Any, *, tenant_id: str, user_id: str,
                video: Mapping[str, Any], rebuild: bool = False) -> dict[str, Any]:
    """给一条视频建分层时间索引（幂等；已 ready 且同版本时 skipped）。"""
    from ...retrieval import segment_service

    video_id = str(video.get("id") or "")
    if not video_id:
        return _fail("video_missing", "没有指定视频。", "No video was specified.")
    if media_path(settings, video) is None:
        return _fail("media_missing",
                     "这条视频的文件不在本机（可能已被清理或只登记了元数据），无法建索引。",
                     "The media file is not on this host (cleaned up or metadata-only); "
                     "cannot build an index.")
    cpu_started = time.process_time()
    wall_started = time.monotonic()
    try:
        result = segment_service.build_index(
            db, settings, tenant_id=tenant_id, user_id=user_id, video=dict(video),
            rebuild=bool(rebuild))
    except Exception as exc:  # noqa: BLE001 - 建索引失败必须如实降级
        failure = _fail("index_failed", f"建索引失败：{type(exc).__name__}: {exc}",
                        f"Index build failed: {type(exc).__name__}: {exc}")
        failure["cost_entries"] = [_index_cost_entry({}, cpu_started, wall_started)]
        return failure
    cost_entries = [_index_cost_entry(result or {}, cpu_started, wall_started)]
    status = str((result or {}).get("status") or "")
    if status == "failed":
        failure = _fail("index_failed",
                        f"建索引失败：{(result or {}).get('error') or 'unknown'}",
                        f"Index build failed: {(result or {}).get('error') or 'unknown'}",
                        result=result)
        failure["cost_entries"] = cost_entries
        return failure
    return {"ok": True, "video_id": video_id, "status": status,
            "segments": int((result or {}).get("segments") or 0),
            "version": (result or {}).get("version", ""),
            "rebuild": bool(rebuild), "result": result,
            "cost_entries": cost_entries}


# -- run_stage -----------------------------------------------------------

def _stage_payload(run: Any, artifacts: Any) -> dict[str, Any]:
    rec = getattr(run, "record", None)
    status = getattr(getattr(rec, "status", None), "value", "") or ""
    name = str(getattr(rec, "stage", "") or "")
    artifact = None
    try:
        candidate = artifacts.path(name)
        if candidate.is_file():
            artifact = str(candidate)
    except Exception:  # noqa: BLE001 - 产物名异常不该盖住阶段结论
        artifact = None
    return {
        "ok": status == "ready",
        "stage": name,
        "status": status or "unknown",
        "skipped": bool(getattr(run, "skipped", False)),
        "error": str(getattr(rec, "error", "") or ""),
        "attempts": int(getattr(rec, "attempts", 0) or 0),
        "key": str(getattr(rec, "key", "") or ""),
        "artifact": artifact,
    }


def run_stage(db: Any, settings: Any, *, tenant_id: str, user_id: str,
              video: Mapping[str, Any], stage: str, heavy: bool = False,
              lang: str = "zh", asr_service: Any = None) -> dict[str, Any]:
    """跑单个 BUILD 阶段；重阶段必须先显式 `heavy=true`（并受时长上限约束）。"""
    from ...catalog.artifacts import ArtifactStore
    from ...catalog.paths import catalog_root
    from ...catalog.store import CatalogStore

    name = str(stage or "").strip().lower()
    if name not in STAGES:
        return _fail("unknown_stage",
                     f"未知阶段 {name!r}；可选：{', '.join(STAGES)}。",
                     f"Unknown stage {name!r}; choose from: {', '.join(STAGES)}.",
                     stages=list(STAGES))
    video_id = str(video.get("id") or "")
    path = media_path(settings, video)
    if path is None:
        return _fail("media_missing",
                     "这条视频的文件不在本机，无法跑阶段。",
                     "The media file is not on this host; the stage cannot run.")
    duration = float(video.get("duration_s") or 0.0)
    if name in HEAVY_STAGES and not heavy:
        return _fail("heavy_opt_in_required",
                     f"阶段 {name} 会跑整段视频（检测/OCR/ASR/嵌入），需要显式 heavy=true 才执行；"
                     "长视频建议改用 run_pipeline 的任务队列。",
                     f"Stage {name} runs the whole video (detect/OCR/ASR/embed) and requires explicit "
                     "heavy=true; for long videos use the run_pipeline task queue instead.",
                     stage=name, duration_s=duration)
    if name in HEAVY_STAGES and duration > HEAVY_MAX_DURATION_S:
        return _fail("too_long_for_tool",
                     f"阶段 {name} 只支持 ≤{int(HEAVY_MAX_DURATION_S)} 秒的同步执行；"
                     f"这条视频 {duration:.0f} 秒，请改用 run_pipeline。",
                     f"Stage {name} runs synchronously only for ≤{int(HEAVY_MAX_DURATION_S)}s; "
                     f"this video is {duration:.0f}s — use run_pipeline instead.",
                     stage=name, duration_s=duration)

    root = catalog_root(_var_dir(settings), video_id)
    root.mkdir(parents=True, exist_ok=True)
    store = CatalogStore(root, video_id=video_id)
    artifacts = ArtifactStore(root)
    sha = str(video.get("sha256") or "")
    cpu_started = time.process_time()
    wall_started = time.monotonic()
    try:
        if name == "timebase":
            from ...catalog.timebase_stage import run_timebase

            run = run_timebase(store, artifacts, path=str(path), content_hash=sha)
        elif name == "shots":
            from ...catalog.shots_stage import run_shots

            run = run_shots(store, artifacts, path=str(path), content_hash=sha)
        elif name == "detect":
            from ...catalog.detect_stage import run_detect

            run = run_detect(store, artifacts, path=str(path), content_hash=sha)
        elif name == "ocr":
            from ...catalog.ocr_stage import run_ocr

            run = run_ocr(store, artifacts, path=str(path), content_hash=sha,
                          lang="en" if str(lang).lower() == "en" else "zh")
        elif name == "asr":
            from ...catalog.asr_stage import run_asr

            run = run_asr(
                store,
                artifacts,
                path=str(path),
                content_hash=sha,
                duration_s=duration,
                lang="en" if str(lang).lower() == "en" else "zh",
                service=asr_service,
                tenant_id=tenant_id,
                user_id=user_id,
                investigation_id=f"inv_catalog_{video_id}",
                source_id=video_id,
                timebase_id=str(video.get("timebase_id") or f"tb_{video_id}"),
                timebase_version=str(video.get("timebase_version") or "container-hint@1"),
            )
        else:
            from ...catalog.embed_stage import run_embed

            run = run_embed(store, artifacts, db=db, video=dict(video),
                            settings=settings, content_hash=sha)
    except Exception as exc:  # noqa: BLE001 - 缺依赖（视觉档案/检测器）必须显式说明
        failure = _fail("stage_error", f"阶段 {name} 未执行：{type(exc).__name__}: {exc}",
                        f"Stage {name} did not run: {type(exc).__name__}: {exc}", stage=name)
        failure["cost_entries"] = [_unmeasured_stage_cost(name, cpu_started, wall_started)]
        return failure
    payload = _stage_payload(run, artifacts)
    payload["cost_entries"] = [_stage_cost_entry(run, artifacts, name, cpu_started, wall_started)]
    if name == "asr":
        artifact = artifacts.payload("asr") or {}
        # Return bounded, read-only speech facts.  Full word-timed observations stay
        # in the authorized catalog artifact rather than inflating the tool response.
        payload.update({
            "speech_coverage": artifact.get("coverage"),
            "speech_cost": artifact.get("cost"),
            "speech_backend": artifact.get("backend"),
            "speaker_status": artifact.get("speaker_status", "unknown"),
            "speaker_state": artifact.get("speaker_state", "speaker_unknown"),
            "audio_reason": artifact.get("reason"),
            "diarization_gap": (artifact.get("diarization") or {}).get("capability_gap"),
            "quality": getattr(getattr(run, "record", None), "quality", None),
        })
    if not payload["ok"]:
        payload["message"] = _msg(
            f"阶段 {name} 未成功（{payload['status']}）：{payload['error'] or '原因未记录'}",
            f"Stage {name} did not succeed ({payload['status']}): "
            f"{payload['error'] or 'no reason recorded'}")
    return payload


# -- run_pipeline（plan → confirm） --------------------------------------

def _default_pack(mode: str) -> str:
    return {"analyze": "traffic", "statistics": "flow_stats",
            "monitoring": "zone_intrusion"}.get(mode, "traffic")


def _resolve_caps(db: Any, settings: Any, box: Any, *, user_id: str, lang: str) -> dict[str, Any]:
    """模型能力声明；解析失败就返回空（规划器会如实标“未校验”）。"""
    if box is None:
        return {}
    try:
        resolved = modelconfig.resolve(
            db, settings, box, user_id=user_id, lang=lang,
            fast_default=settings.default_fast_model if hasattr(settings, "default_fast_model")
            else "doubao-seed-1.6-flash",
            strong_default=settings.default_strong_model if hasattr(settings, "default_strong_model")
            else "doubao-seed-1.6")
    except Exception:  # noqa: BLE001 - 能力探测失败不阻塞规划
        return {}
    return {
        "model_configured": bool(getattr(resolved, "configured", False)),
        "vision_ok": bool(getattr(resolved, "vision_ok", False)),
        "model_label": str(getattr(resolved, "label", "") or ""),
    }


def plan_run(db: Any, settings: Any, *, tenant_id: str, user_id: str,
             video: Mapping[str, Any], question: str, pack: str = "", mode: str = "",
             preset: str = "standard", params: Mapping[str, Any] | None = None,
             task_id: str = "", box: Any = None, lang: str = "zh") -> dict[str, Any]:
    """规划一次整段管线；**不建任务**。返回代价、确认要求与可执行 task_spec。"""
    video_id = str(video.get("id") or "")
    if not video_id:
        return _fail("video_missing", "没有指定视频。", "No video was specified.")
    if media_path(settings, video) is None:
        return _fail("media_missing",
                     "这条视频的文件不在本机，无法执行全流程分析。",
                     "The media file is not on this host; the pipeline cannot run.")
    resolved_mode = str(mode or "").strip()
    pack_id = str(pack or "").strip() or _default_pack(resolved_mode)
    caps = _resolve_caps(db, settings, box, user_id=user_id, lang=lang)
    try:
        plan = pipeline_tool.plan_pipeline(
            video=dict(video), pack=pack_id, question=question, budget=preset,
            settings=settings, task_id=str(task_id or ""), params=dict(params or {}) or None,
            capabilities=caps or None)
    except Exception as exc:  # noqa: BLE001 - 规划失败必须有稳定原因
        return _fail("plan_failed", f"规划失败：{type(exc).__name__}: {exc}",
                     f"Planning failed: {type(exc).__name__}: {exc}")
    if not plan.get("ok"):
        gap = plan.get("capability_gap") or {}
        return {"ok": False, "reason": "capability_gap",
                "code": gap.get("code") or (plan.get("reasons") or [{}])[0].get("code") or "gap",
                "message": _msg(plan.get("reason_zh") or gap.get("detail_zh") or "",
                                plan.get("reason_en") or gap.get("detail_en") or ""),
                "plan": plan}
    plan_id = "pl_" + hashlib.sha256(
        f"{tenant_id}:{user_id}:{time.time()}:{video_id}".encode("utf-8")).hexdigest()[:20]
    plan["plan_id"] = plan_id
    plan["capabilities"] = caps
    plan["mode"] = resolved_mode or _default_pack_mode(pack_id)
    plan["requested_pack"] = pack_id
    plan["requires_confirmation"] = True
    plan["next_action"] = {
        "tool": "run_pipeline",
        "args_hint": {"plan_id": plan_id, "confirm": True},
        "note_zh": "把计划与代价展示给用户；用户明确确认后，在下一轮再调用 run_pipeline(confirm=true)。",
        "note_en": "Show the plan and cost to the user; only after explicit confirmation call "
                   "run_pipeline(confirm=true) in a later turn.",
    }
    return {"ok": True, "plan": plan}


def _default_pack_mode(pack_id: str) -> str:
    try:
        from ...packs import loader as packs_loader

        pack = packs_loader.load_pack(pack_id)
        return str(getattr(pack.manifest, "analysis_mode", "") or "")
    except Exception:  # noqa: BLE001 - 取不到就留空，提交时由 planner 校验兜底
        return ""


def _plans_dir(settings: Any) -> Path:
    path = _var_dir(settings) / "agent_plans"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_plan(settings: Any, plan: Mapping[str, Any], *, tenant_id: str, user_id: str,
              conversation_id: str, user_text: str) -> str:
    """把计划落盘，返回 plan_id；确认阶段靠这份文件，不靠模型记忆。"""
    plan_id = str(plan.get("plan_id") or "")
    if not PLAN_ID_RE.match(plan_id):
        raise ValueError("plan_id 非法")
    record = {
        "schema": "panoptes.agent_plan/v1",
        "plan_id": plan_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "conversation_id": str(conversation_id or ""),
        "user_text_hash": _text_hash(user_text),
        "created_at": time.time(),
        "expires_at": time.time() + PLAN_TTL_S,
        "status": "pending",
        "task_id": "",
        "plan": dict(plan),
    }
    path = _plans_dir(settings) / f"{plan_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return plan_id


def load_plan(settings: Any, plan_id: str) -> dict[str, Any] | None:
    if not PLAN_ID_RE.match(str(plan_id or "")):
        return None
    path = _plans_dir(settings) / f"{plan_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _affirmative(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return any(word in lowered for word in _CONFIRM_ZH) or any(
        word in lowered for word in _CONFIRM_EN)


def _quota_exhausted(db: Any, tenant_id: str) -> bool:
    try:
        tenant = repo.get_tenant(db, tenant_id) or {}
    except Exception:  # noqa: BLE001 - 查不到配额就不拦，交给提交路径的既有闸门
        return False
    quota = int(tenant.get("call_quota") or 0)
    return bool(quota) and int(tenant.get("calls_used") or 0) >= quota


def submit_task(db: Any, settings: Any, box: Any, *, tenant_id: str, user_id: str,
                video: Mapping[str, Any], task_spec: Mapping[str, Any],
                lang: str = "zh") -> dict[str, Any]:
    """按 task_spec 建任务并入队；队列不可用时不建孤儿任务。"""
    runner = tasks.get_runner()
    if runner is None:
        return _fail("queue_unavailable",
                     "任务队列不在本进程（可能跑在单独的 worker 里），无法从对话直接提交；"
                     "请在任务页提交，或先启动平台服务。",
                     "The task queue is not in this process (it may run in a separate worker); "
                     "submit from the task page or start the platform service.")
    if _quota_exhausted(db, tenant_id):
        return _fail("quota_exceeded", "本租户的调用额度已耗尽，不能提交新的计费任务。",
                     "This tenant's call quota is exhausted; no billable task can be submitted.")
    mode = str(task_spec.get("mode") or "analyze")
    if mode not in ("analyze", "statistics", "monitoring", "superpod"):
        return _fail("mode_invalid", f"不支持的提交模式：{mode}", f"Unsupported task mode: {mode}")
    resolved = None
    if box is not None:
        try:
            resolved = modelconfig.resolve(
                db, settings, box, user_id=user_id, lang=lang,
                fast_default=getattr(settings, "default_fast_model", "doubao-seed-1.6-flash"),
                strong_default=getattr(settings, "default_strong_model", "doubao-seed-1.6"))
        except Exception:  # noqa: BLE001 - 解析失败按未配置处理（提交让引擎如实失败）
            resolved = None
    models_ready = bool(resolved is not None and getattr(resolved, "configured", False)
                        and mode in ("analyze", "superpod"))
    params = task_spec.get("params") or {}
    task_params = ""
    if mode == "monitoring":
        task_params = json.dumps({"zones": params.get("zones") or []}, ensure_ascii=False)
    try:
        task = repo.create_task(
            db, tenant_id=tenant_id, user_id=user_id,
            video_id=str(video.get("id") or ""), mode=mode,
            concern=str(task_spec.get("concern") or "")[:2000],
            pack=str(task_spec.get("pack") or _default_pack(mode)),
            strictness=str(task_spec.get("strictness") or "normal"),
            lang=str(task_spec.get("lang") or lang),
            model_source=str(getattr(resolved, "source", "none") or "none") if models_ready else "none",
            model_label=str(getattr(resolved, "label", "") or "") if models_ready else "",
            model_profile_id=str(getattr(resolved, "profile_id", "") or "") if models_ready else "",
            model_fast=str(getattr(resolved, "fast_model", "") or "") if models_ready else "",
            model_strong=str(getattr(resolved, "strong_model", "") or "") if models_ready else "",
            params=task_params)
    except Exception as exc:  # noqa: BLE001 - 建任务失败如实返回
        return _fail("submit_failed", f"建任务失败：{type(exc).__name__}: {exc}",
                     f"Task creation failed: {type(exc).__name__}: {exc}")
    runner.submit(task["id"])
    return {"ok": True, "task_id": task["id"], "status": task.get("status", "queued"),
            "mode": mode, "pack": task.get("pack", ""), "concern": task.get("concern", ""),
            "model": task.get("model_label", "")}


def confirm_run(db: Any, settings: Any, *, tenant_id: str, user_id: str,
                plan_id: str, user_text: str, conversation_id: str = "",
                box: Any = None, lang: str = "zh") -> dict[str, Any]:
    """确认并提交一个待确认计划；确认证据必须来自**用户本轮原话**。"""
    record = load_plan(settings, plan_id)
    if not record:
        return _fail("plan_not_found",
                     "找不到这个计划（可能已过期或被清理）；请重新规划。",
                     "No such plan (expired or cleaned up); plan the run again.")
    if str(record.get("tenant_id")) != str(tenant_id) or str(record.get("user_id")) != str(user_id):
        # 跨账号一律与不存在同形（宪法：租户隔离）。
        return _fail("plan_not_found", "找不到这个计划。", "No such plan.")
    if str(record.get("status")) == "submitted":
        return {"ok": True, "task_id": record.get("task_id", ""), "already_submitted": True,
                "plan_id": plan_id}
    if float(record.get("expires_at") or 0) < time.time():
        return _fail("plan_expired",
                     "这个计划已超过 30 分钟，需要重新规划（预算与代价可能已变化）。",
                     "This plan is older than 30 minutes; plan again (budget and cost may have changed).")
    plan_conv = str(record.get("conversation_id") or "")
    if plan_conv and conversation_id and plan_conv != str(conversation_id):
        return _fail("plan_wrong_conversation",
                     "这个计划属于另一个会话，不能在这里确认。",
                     "This plan belongs to another conversation and cannot be confirmed here.")
    if not _affirmative(user_text):
        return _fail("confirmation_missing",
                     "还没有看到用户明确确认（例如「确认执行」）。先把计划与代价说清楚，"
                     "等用户同意后再提交。",
                     "No explicit user confirmation was seen (e.g. \"confirm and run\"). Present the "
                     "plan and cost first and wait for the user's approval.")
    if _text_hash(user_text) == str(record.get("user_text_hash") or ""):
        return _fail("confirmation_same_turn",
                     "确认必须来自用户的新一轮消息，不能用规划时的原话自我确认。",
                     "Confirmation must come from a new user turn, not the planning message itself.")
    video = repo.get_video(db, tenant_id, str((record.get("plan") or {}).get("task_spec", {})
                                              .get("video_id") or ""), user_id)
    if not video:
        return _fail("video_missing",
                     "计划里的视频不存在或不属于当前账号，不能提交。",
                     "The video in this plan does not exist or is not owned by this account.")
    result = submit_task(db, settings, box, tenant_id=tenant_id, user_id=user_id,
                         video=video, task_spec=(record.get("plan") or {}).get("task_spec") or {},
                         lang=lang)
    if not result.get("ok"):
        return result
    record["status"] = "submitted"
    record["task_id"] = result["task_id"]
    record["submitted_at"] = time.time()
    path = _plans_dir(settings) / f"{plan_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return {**result, "plan_id": plan_id, "confirmed_by_user": True}


__all__ = [
    "HEAVY_MAX_DURATION_S",
    "HEAVY_STAGES",
    "PLAN_ID_RE",
    "PLAN_TTL_S",
    "STAGES",
    "build_index",
    "compound_execution_outcome",
    "compound_step_descriptor",
    "confirm_run",
    "load_plan",
    "media_path",
    "plan_run",
    "register_compound_tools",
    "run_stage",
    "save_plan",
    "submit_task",
]
