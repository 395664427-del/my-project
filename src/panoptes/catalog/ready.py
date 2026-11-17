"""目标驱动的目录就绪与真实预处理状态（033 T033 / 043 T088）。

``ready_for(goal)`` 回答“这个目标需要哪些 stage、记录与产物是否可信、当前目录
代际是什么”。需要 BUILD 时可通过 ``session_catalog`` 复用 SessionCatalog/
SessionBuild：缺目录会真实 queued/building，坏状态或缺执行器会明确 blocked，
绝不把目录缺口静默改成 direct。

``direct_pass`` 只描述一种受限能力：默认 ``executable=False``，只有调用方明确
传 ``user_selected_direct=True`` 和一个合法 ``direct_window`` 时才可执行。它
永远不是目录等价物，也不能回答跨时问题。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .artifacts import ArtifactStore
from .stages import StageRecord
from .store import CatalogError, CatalogStore

#: 目标 → 必需 stage（顺序即展示顺序）。新增目标必须同时补这里与测试。
GOAL_STAGES: dict[str, tuple[str, ...]] = {
    "locate": ("timebase", "shots"),
    "timeline": ("timebase", "shots"),
    "measure": ("timebase", "shots"),
    "count": ("timebase", "shots", "tracks"),
    "read_text": ("timebase", "shots", "ocr"),
    "speech": ("timebase", "asr"),
    "reference": ("timebase", "shots"),
}

_BUILD_HINTS: dict[str, tuple[str, str]] = {
    "timebase": ("补建时基：固化 fps / 帧数 / 漂移（T026）",
                 "build the timebase: freeze fps / frame count / drift (T026)"),
    "shots": ("补建分镜：切出镜头区间并校验覆盖（T027）",
              "build the shot split: shot intervals with full coverage (T027)"),
    "tracks": ("补建全片检测跟踪：2fps 全画幅检测 + 轨迹（T028）",
               "build full-video detection and tracking: 2 fps full-frame + tracks (T028)"),
    "ocr": ("补建 OCR 文本索引：字幕带 / 文字候选帧（T030）",
            "build the OCR text index: subtitle bands / text candidate frames (T030)"),
    "asr": ("补建 ASR 音频转写（T031；配置后端/权重后重试；无语音源会如实 failed）",
            "build ASR speech transcription (T031; configure a backend/weights and retry; "
            "no-speech sources fail honestly)"),
}

_ARTIFACT_NAMES: dict[str, str] = {
    "timebase": "timebase",
    "shots": "shots",
    "tracks": "tracks",
    "ocr": "ocr",
    "asr": "asr",
}


def _build_hint(stage: str) -> tuple[str, str]:
    return _BUILD_HINTS.get(stage, (f"补建 stage：{stage}", f"build the stage: {stage}"))


def _status_hint(stage: str, record: StageRecord | None) -> tuple[str, str]:
    if record is None:
        return _build_hint(stage)
    status = record.status.value
    if status == "failed":
        error = str(record.error or "").strip()
        detail = f"（{error[:120]}）" if error else ""
        return (f"上次失败{detail}：先修原因再重试该 stage",
                f"last attempt failed{detail}: fix the cause and retry this stage")
    if status == "stale":
        reason = str(record.stale_reason or "").strip()
        detail = f"（{reason[:120]}）" if reason else ""
        return (f"已过期{detail}：上游/参数变了，需要重跑该 stage",
                f"stale{detail}: upstream or params changed; rerun this stage")
    if status == "building":
        return ("上次没跑完（进程中断）或仍在 BUILD：等待真实进度或重跑该 stage，不回退 direct",
                "the last run did not finish (interrupted), or the stage is still building: "
                "wait for real progress or rerun this stage without a direct fallback")
    if status == "ready":
        return ("已就绪", "ready")
    return (f"状态未知（{status}）：先检查目录状态文件",
            f"unknown status ({status}): check the catalog state file")


def _direct_window(user_selected_direct: bool, value: Mapping[str, Any] | None) -> dict[str, float] | None:
    if not user_selected_direct:
        if value is not None:
            raise ValueError("user_selected_direct=True is required when direct_window is supplied")
        return None
    if not isinstance(value, Mapping):
        raise ValueError("direct_window is required for an explicit direct_pass")
    try:
        start = float(value["t_start"])
        end = float(value["t_end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("direct_window must contain numeric t_start/t_end") from exc
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ValueError("direct_window must satisfy 0 <= t_start < t_end and finite values")
    return {"t_start": start, "t_end": end}


def _alternative(
    ready: bool,
    missing: list[dict[str, Any]],
    *,
    selected: bool,
    window: dict[str, float] | None,
) -> dict[str, Any]:
    """Describe direct_pass without making it an automatic or catalog-equivalent path."""
    if selected:
        detail_zh = (f"用户已显式选择 direct_pass，仅查看 {window['t_start']:.3f}–"
                     f"{window['t_end']:.3f}s 单窗口；不冒充目录，不能回答跨时问题")
        detail_en = (f"the user explicitly selected direct_pass for the single window "
                     f"{window['t_start']:.3f}-{window['t_end']:.3f}s; it is not a catalog "
                     "and cannot answer cross-time questions")
    elif ready:
        detail_zh = ("所需 stage 均已就绪：可直接查询目录（索引级结论，不是逐帧看画面）；"
                     "direct_pass 仅在用户显式选择并给出单窗口后可执行，不能冒充目录")
        detail_en = ("all required stages are ready: query the catalog directly (index-level, "
                     "not frame-by-frame inspection); direct_pass is executable only after explicit "
                     "user selection with one window and is never catalog-equivalent")
    else:
        gaps = "、".join(f"{item['stage']}({item['status']})" for item in missing)
        detail_zh = (f"direct_pass 默认不可执行；只有用户显式选择并给出单窗口后才可作为受限替代，"
                     f"不能回答跨时问题或冒充目录；建议先补建：{gaps}")
        detail_en = (f"direct_pass is not executable by default; explicit user selection with one "
                     f"window is required, and it cannot answer cross-time questions or replace the "
                     f"catalog; build first: {gaps}")
    return {
        "action": "direct_pass",
        # Kept for the 033 read API: the capability exists, but is not executable
        # until the explicit user selection below is supplied.
        "available": True,
        "executable": selected,
        "selected": selected,
        "automatic": False,
        "requires_explicit_user_selection": True,
        "requires_window": True,
        "scope": "single_window",
        "window": window,
        "catalog_equivalent": False,
        "can_answer_cross_time": False,
        "reason_code": "explicit_user_window" if selected else "not_selected_catalog_required",
        "detail_zh": detail_zh,
        "detail_en": detail_en,
    }


def _generation(store: CatalogStore, provider: Any = None) -> str | None:
    # Lazy import avoids the SessionCatalog -> ready_for module cycle and reuses the
    # existing real stage-key generation instead of inventing a ready/missing label.
    from ..agent.session.catalog import catalog_generation

    return catalog_generation(store, generation_provider=provider)


def _action(
    action: str,
    zh: str,
    en: str,
    *,
    available: bool = True,
    **extra: Any,
) -> dict[str, Any]:
    return {"action": action, "available": available, "automatic": False,
            "detail_zh": zh, "detail_en": en, **extra}


def _next_actions(result: Mapping[str, Any], *, auto_start: bool) -> list[dict[str, Any]]:
    status = str(result.get("status") or "blocked")
    reason = str(result.get("reason_code") or "")
    build = result.get("build") if isinstance(result.get("build"), Mapping) else {}
    preprocessing = result.get("preprocessing") if isinstance(result.get("preprocessing"), Mapping) else {}
    build_id = str(build.get("build_id") or preprocessing.get("build_id") or "")
    if status == "ready":
        return [_action("query_catalog", "按 goal 查询已校验目录与产物。",
                        "query the validated catalog and artifacts for this goal",
                        goal=result.get("goal"), generation=result.get("generation"))]
    if status == "queued":
        actions = []
        if build_id and not auto_start:
            actions.append(_action(
                "start_build", "启动已持久化的 queued BUILD。",
                "start the durable queued BUILD", build_id=build_id,
                interface="SessionBuild.start"))
        if build_id:
            actions.append(_action(
                "poll_build", "轮询 BUILD 状态；完成前不得宣称目录就绪。",
                "poll BUILD status; do not claim catalog readiness before completion",
                build_id=build_id, interface="SessionBuild.status"))
        return actions
    if status == "building":
        return [_action(
            "poll_build", "目录正在 BUILD；轮询真实阶段状态与产物。",
            "the catalog is building; poll real stage state and artifacts",
            build_id=build_id or None,
            goal=None if build_id else result.get("goal"),
            interface="SessionBuild.status" if build_id else "SessionCatalog.status")]
    if reason == "catalog_corrupt":
        return [_action(
            "repair_catalog_state",
            "先人工检查并修复 catalog.json；只有确认丢弃旧目录时才 reset(force=True)，随后重建。",
            "inspect and repair catalog.json first; reset(force=True) only after explicitly "
            "accepting old-catalog loss, then rebuild",
            interface="CatalogStore.reset(force=True)", requires_confirmation=True)]
    if reason == "catalog_builder_unavailable":
        return [_action(
            "configure_catalog_builder",
            "为同一 CatalogStore 注入带真实 stage handlers 的 SessionBuild，再调用 preprocess。",
            "inject a SessionBuild with real stage handlers for the same CatalogStore, then retry preprocess",
            interface="SessionCatalog.preprocess", requires={"builder": "SessionBuild"})]
    if reason == "catalog_stage_failed":
        return [_action(
            "inspect_failed_stage",
            "先读取该 stage 的质量/失败事实并修复 provider；修复前不得重试或改用 direct。",
            "inspect the stage quality/failure facts and fix the provider first; do not retry "
            "blindly or substitute direct",
            goal=result.get("goal"), interface="CatalogStore.quality_report")]
    if status == "blocked" and build_id:
        return [_action(
            "resume_build", "修复失败原因后恢复该 BUILD；保留已有检查点。",
            "fix the failure cause and resume this BUILD while retaining valid checkpoints",
            build_id=build_id, interface="SessionBuild.resume", requires_confirmation=True)]
    return [_action(
        "enqueue_catalog_build",
        "通过 SessionCatalog.preprocess 持久化 queued BUILD；不得以 direct 代替。",
        "persist a queued BUILD through SessionCatalog.preprocess; never substitute a direct pass",
        interface="SessionCatalog.preprocess", requires={"builder": "SessionBuild"})]


def ready_for(
    goal: str,
    store: CatalogStore,
    *,
    artifacts: ArtifactStore | None = None,
    generation_provider: Any = None,
    session_catalog: Any = None,
    auto_queue: bool = False,
    investigation_id: str = "",
    fingerprint: Mapping[str, Any] | None = None,
    scope: Mapping[str, Any] | None = None,
    auto_start: bool = True,
    user_selected_direct: bool = False,
    direct_window: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return stage/artifact/generation facts and, optionally, real BUILD lifecycle.

    ``session_catalog`` must wrap the same store. With ``auto_queue=True`` this
    delegates to ``SessionCatalog.preprocess``; otherwise it delegates to
    ``SessionCatalog.status``. The low-level stage facts are retained even when a
    corrupt catalog makes the Session facade fail closed.
    """
    key = str(goal or "").strip().lower()
    if key not in GOAL_STAGES:
        supported = "/".join(GOAL_STAGES)
        raise ValueError(f"未知 goal {goal!r}；支持：{supported}")
    window = _direct_window(user_selected_direct, direct_window)
    if auto_queue and user_selected_direct:
        raise ValueError("auto_queue and explicit direct_pass are mutually exclusive")
    if auto_queue and session_catalog is None:
        raise ValueError("session_catalog is required when auto_queue=True")
    required = GOAL_STAGES[key]
    try:
        records = store.records()
        store_error = ""
    except CatalogError as exc:
        records = {}
        store_error = f"{type(exc).__name__}: {exc}"
    generation = _generation(store, generation_provider)

    ready_stages: list[str] = []
    missing: list[dict[str, Any]] = []
    stage_facts: list[dict[str, Any]] = []
    for stage in required:
        record = records.get(stage)
        record_status = record.status.value if record is not None else "missing"
        status = record_status
        name = _ARTIFACT_NAMES.get(stage, stage)
        artifact_exists = artifacts.exists(name) if artifacts is not None else None
        artifact = {"name": name, "path": f"artifacts/{name}.json",
                    "checked": artifacts is not None, "exists": artifact_exists}
        if store_error:
            status = "unknown"
            hint_zh = f"目录状态读不出来（{store_error[:120]}）：先修复目录状态或重建"
            hint_en = (f"catalog state is unreadable ({store_error[:120]}): repair or rebuild "
                       "the catalog state first")
        elif record_status == "ready" and artifacts is not None and not artifact_exists:
            status = "artifact_missing"
            hint_zh = f"状态说 ready，但产物 artifacts/{name}.json 不见了：需要重建该 stage"
            hint_en = (f"state says ready but artifacts/{name}.json is missing: rebuild this stage")
            hint_zh_base, hint_en_base = _build_hint(stage)
            hint_zh = f"{hint_zh}；{hint_zh_base}"
            hint_en = f"{hint_en}; {hint_en_base}"
        elif record_status == "ready":
            ready_stages.append(stage)
            hint_zh, hint_en = _status_hint(stage, record)
        else:
            hint_zh, hint_en = _status_hint(stage, record)
        fact = {"stage": stage, "status": status, "record_status": record_status,
                "key": str(record.key or "") if record is not None else "",
                "version": str(record.version or "") if record is not None else "",
                "artifact": artifact, "artifact_exists": artifact_exists}
        stage_facts.append(fact)
        if status != "ready":
            missing.append({"stage": stage, "status": status, "record_status": record_status,
                            "artifact": dict(artifact), "hint_zh": hint_zh, "hint_en": hint_en})

    ready = not missing
    statuses = {str(item["status"]) for item in missing}
    if ready:
        status, reason = "ready", "catalog_ready"
    elif "building" in statuses:
        status, reason = "building", "catalog_building"
    elif store_error or "unknown" in statuses:
        status, reason = "blocked", "catalog_corrupt"
    elif "failed" in statuses:
        status, reason = "blocked", "catalog_stage_failed"
    else:
        status, reason = "blocked", "catalog_build_required"
    alternative = _alternative(ready, missing, selected=user_selected_direct, window=window)
    result: dict[str, Any] = {
        "goal": key,
        "ready": ready,
        "status": status,
        "mode": "catalog" if ready else "preprocessing",
        "direct": False,
        "reason_code": reason,
        "generation": generation,
        "required": list(required),
        "ready_stages": ready_stages,
        "missing": missing,
        "stages": stage_facts,
        "stage_status": {item["stage"]: item["status"] for item in stage_facts},
        "artifacts": {item["stage"]: dict(item["artifact"]) for item in stage_facts},
        "alternative": alternative,
    }

    if session_catalog is not None:
        other_store = getattr(session_catalog, "store", None)
        if other_store is None or str(other_store.root) != str(store.root):
            raise ValueError("session_catalog must wrap the same CatalogStore root")
        if auto_queue:
            lifecycle = session_catalog.preprocess(
                key,
                investigation_id=investigation_id,
                fingerprint=fingerprint or {},
                scope=scope,
                auto_start=auto_start,
            )
        else:
            lifecycle = session_catalog.status(key)
        stage_truth = {name: result[name] for name in
                       ("required", "ready_stages", "missing", "stages", "stage_status", "artifacts")}
        lifecycle_alternative = lifecycle.get("alternative") or {}
        result = {**result, **lifecycle, **stage_truth}
        result["alternative"] = {**lifecycle_alternative, **alternative}

    result["next_actions"] = _next_actions(result, auto_start=auto_start)
    if user_selected_direct:
        result["next_actions"] = [*result["next_actions"], _action(
            "direct_pass", "仅执行用户显式选择的单窗口；不得宣称完成目录调查。",
            "run only the explicitly selected single window; never claim catalog investigation",
            window=window, scope="single_window", catalog_equivalent=False)]
    return result


__all__ = ["GOAL_STAGES", "ready_for"]
