"""多视频/多摄像头调查（011 FR-045–049；033 T073 A4 迁移骨架）。

**T073 迁移状态（如实）**：`investigate` 已从"独立执行体"改为
**外层 for-each + 三态合并 + dossier 视图**：

```
videos ──for each──▶ child（单视频账本/覆盖/claims）
                        │
                        └─ merge_sources（agree/conflict/insufficient_evidence）
                              │
                              └─ compose_dossier（只作输出格式，不再产生判断）
```

每条 child 的账本/覆盖/claims 由 `agent/loop/multisource.ChildRun` 承载；合并与覆盖
并集由 `multisource.merge_sources` / `union_coverage` 负责（不再在本文件里重新实现）。
真正的单视频执行体（`loop.service.run_once`，会调用模型）**尚未接线**：默认执行器只读
既有分析产物（`artifacts_only_skeleton`），测试可注入 `run_child` 跑合成子勘查。

因此 `execution_consistency="bypass_pending_migration"` 标注**暂时保留**（contract 测试
也要求它）；`migration.status="for_each_skeleton"` 明确说明"for-each + merge 已完成、
真实执行器未完成"，不得对外说"A4 已完全迁移"。

**边界**：不做身份确认或责任认定；没有已分析产物时如实写"没有已分析事件"，不把
"没有分析"当成"没有异常"。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ..platform import repo
from ..platform.config import PlatformSettings
from ..platform.db import Database
from ..platform.security import gen_id
from . import composer, search_tools, timeline as timeline_mod
from .loop import coverage as coverage_mod
from .loop import multisource as multisource_mod


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh, "en": en}


#: T103/FR-076：A4 迁移完成前，所有 A4 产物必须自带口径标注。
#: T073 只完成了 for-each + 三态合并 + dossier 视图；单视频真实执行器未接线，
#: 所以标注保留（contract 测试 `test_a4_consistency_label` 也依赖该值）。
EXECUTION_CONSISTENCY = "bypass_pending_migration"
EXECUTION_CONSISTENCY_NOTE = _localized(
    "A4 已改为外层 for-each + 三态合并（dossier 仅作输出格式），但单视频执行体尚未接"
    "同一循环的 run_once 真实执行：执行口径仍不一致，迁移完成前保留此标注。",
    "A4 now runs as an outer for-each plus tri-state merge (dossier is output only), but "
    "the per-video executor is not yet wired to the same loop's run_once: the execution "
    "semantics still differ, so this migration label remains until that wiring is done.",
)

#: T073 迁移状态（与 execution_consistency 分开：一个说"口径仍不一致"，一个说"做到哪"）。
MIGRATION_STATUS = "for_each_skeleton"
MIGRATION_MERGE_IMPL = "loop.multisource.merge_sources"

#: 默认单视频执行器名（只读既有产物，不调模型）。
EXECUTOR_ARTIFACTS = "artifacts_only_skeleton"
#: 注入执行器名（测试/上层自定义）。
EXECUTOR_INJECTED = "injected"


def consistency_label() -> dict:
    """A4 口径标注（T103/FR-076）：调用方原样并入响应/产物，不得只写在文档里。"""
    return {
        "execution_consistency": EXECUTION_CONSISTENCY,
        "execution_consistency_note": dict(EXECUTION_CONSISTENCY_NOTE),
    }


def migration_block(*, executor: str, submitted: int, skipped: int) -> dict:
    """T073 迁移完成度（诚实的骨架声明，不是"已迁移完成"）。"""
    return {
        "status": MIGRATION_STATUS,
        "execution_mode": "for_each_dossier_view",
        "merge_impl": MIGRATION_MERGE_IMPL,
        "executor": executor,
        "for_each_wired": True,
        "merge_wired": True,
        "real_executor_wired": executor != EXECUTOR_ARTIFACTS,
        "children_submitted": submitted,
        "children_skipped": skipped,
        "done_zh": [
            "外层 for-each：每个视频一条 ChildRun（独立账本/覆盖/claims/verifier_ref）",
            "三态合并与覆盖并集由 multisource 提供（本文件不重实现）",
            "dossier 只作输出格式，不再产生新判断",
        ],
        "pending_zh": [
            "单视频执行器未接 loop.service.run_once 的真实模型执行（默认只读既有产物）",
            "因此 execution_consistency 标注仍保留为 bypass_pending_migration",
            "未接真实多机位素材/GT；多源 e2e 为合成输入",
        ],
        "done_en": [
            "outer for-each: one ChildRun per video (independent ledger/coverage/claims/verifier_ref)",
            "tri-state merge and coverage union come from multisource (not re-implemented here)",
            "dossier is only an output format; it no longer produces new judgements",
        ],
        "pending_en": [
            "per-video executor not yet wired to loop.service.run_once real model execution "
            "(default reads existing artifacts only)",
            "therefore execution_consistency stays bypass_pending_migration",
            "no real multi-camera material/GT; the multi-source e2e uses synthetic inputs",
        ],
    }


def _events_from_task(task: dict) -> list[dict]:
    run_dir = Path(str(task.get("run_dir") or ""))
    package = run_dir / "player_package.json"
    if not package.is_file():
        return []
    try:
        payload = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = []
    for event in payload.get("events") or []:
        events.append({
            "event_id": event.get("event_id"),
            "type": event.get("type"),
            "name_zh": event.get("name_zh"),
            "name_en": event.get("name_en"),
            "severity": event.get("severity"),
            "state": event.get("state"),
            "t_start": event.get("t_start"),
            "t_end": event.get("t_end"),
        })
    return events


def candidate_links_from_hits(hits: list[dict]) -> list[dict]:
    links: list[dict] = []
    for hit in hits:
        links.append({
            "video_id": hit.get("video_id") or "",
            "task_id": hit.get("task_id") or "",
            "t_start": hit.get("t_start"),
            "t_end": hit.get("t_end"),
            "title": hit.get("title") or "",
            "score": hit.get("score"),
            "band": hit.get("band"),
            "basis": hit.get("basis") or [],
            "label": _localized(
                "外观相似线索（非身份结论）", "Appearance-similarity lead (not identity)"),
            "requires_human_review": True,
        })
    return links


# -- T073：for-each 单视频子视图（默认只读既有产物） --------------------

def _artifact_child_view(video: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]]) -> dict:
    """默认执行器：只读既有分析产物，不重跑模型/不调用网关（迁移未完成的部分）。"""
    video_id = str(video.get("id") or "")
    duration = float(video.get("duration_s") or 0.0)
    events: list[dict] = []
    for task in tasks:
        if str(task.get("video_id") or "") != video_id:
            continue
        events.extend(_events_from_task(dict(task)))
    coverage = coverage_mod.empty(duration)
    note_zh = "按既有分析产物聚合；未重跑模型"
    note_en = "aggregated from existing analysis artifacts; no model re-run"
    if not events:
        note_zh = "没有已分析产物：该路全部未看（不代表没有异常）"
        note_en = ("no analysed artifact for this video: it is entirely unwatched "
                   "(not evidence of no anomaly)")
    return {
        "video_id": video_id,
        "status": "completed",
        "duration_s": duration,
        "coverage": coverage,
        "claims": (),
        "cost": {},
        "events": events,
        "reason_code": "" if events else "no_analyzed_artifacts",
        "note_zh": note_zh,
        "note_en": note_en,
    }


def _child_run_from_view(view: Mapping[str, Any], *, video: Mapping[str, Any],
                         tenant_id: str) -> "multisource_mod.ChildRun":
    video_id = str(video.get("id") or "")
    return multisource_mod.ChildRun(
        video_id=video_id,
        duration_s=float(view.get("duration_s", video.get("duration_s") or 0.0)),
        budget=dict(view.get("budget") or {}),
        coverage=dict(view.get("coverage") or {}),
        verifier_ref=str(view.get("verifier_ref") or f"verifier:{tenant_id}:{video_id}"),
        status=str(view.get("status") or "completed"),
        claims=tuple(view.get("claims") or ()),
        cost=dict(view.get("cost") or {}),
        error_zh=str(view.get("error_zh") or ""),
        error_en=str(view.get("error_en") or ""),
        termination_reason_zh=str(view.get("termination_reason_zh") or ""),
        termination_reason_en=str(view.get("termination_reason_en") or ""),
    )


def investigate(db: Database | None, settings: PlatformSettings, *, tenant_id: str,
                user_id: str, video_ids: list[str], query: str = "", lang: str = "zh",
                time_range: dict | None = None,
                videos: Sequence[Mapping[str, Any]] | None = None,
                run_child: Callable[[Mapping[str, Any], Sequence[Mapping[str, Any]]], Mapping]
                | None = None,
                max_children: int | None = None,
                merge_cost: Mapping[str, Any] | None = None,
                review_cost: Mapping[str, Any] | None = None) -> dict:
    """A4 dossier 视图：外层 for-each 跑子勘查，三态合并后只做输出格式。

    参数（新增的都是**可选**、平台 API 不传）：
    - `videos`：调用方已鉴权/已筛选的视频行；不传时按 `repo.list_videos` 读取；
    - `run_child(video, tasks) -> child_view`：单视频执行器；不传时用只读产物的
      `artifact` 执行器（迁移未完成的部分，不能宣称已接真实执行）；
    - `max_children`：并发上限（默认 `multisource.MAX_CHILDREN=8`），超出部分按
      "未提交"计入覆盖并集（FR-077/080）；
    - `merge_cost` / `review_cost`：父成本分列输入。
    """
    cap = multisource_mod.MAX_CHILDREN if max_children is None else int(max_children)
    if cap < 1:
        raise ValueError("max_children 必须 ≥1")
    if videos is None:
        videos = [
            video for video in repo.list_videos(db, tenant_id, user_id)
            if not video_ids or str(video.get("id")) in video_ids
        ]
    else:
        wanted = {str(item) for item in video_ids if str(item)}
        videos = [dict(video) for video in videos
                  if not wanted or str(video.get("id")) in wanted]
    if not videos:
        return {
            "status": "unavailable",
            "reason": "no_videos",
            "message": _localized("没有选中可用于调查的视频。",
                                  "No videos selected for the investigation."),
            **consistency_label(),
        }

    tasks: list[Mapping[str, Any]] = []
    if db is not None:
        try:
            tasks = list(repo.list_tasks(db, tenant_id, limit=200, user_id=user_id))
        except Exception:  # noqa: BLE001 - 读不到产物就按"没有分析"如实声明
            tasks = []

    submitted = list(videos[:cap])
    skipped = list(videos[cap:])
    executor = EXECUTOR_INJECTED if run_child is not None else EXECUTOR_ARTIFACTS
    children: list[multisource_mod.ChildRun] = []
    child_views: list[dict] = []
    events_by_video: dict[str, list[dict]] = {}
    for video in submitted:
        if run_child is not None:
            raw_view = run_child(video, tasks)
            if not isinstance(raw_view, Mapping):
                raise ValueError("run_child 必须返回 child view 映射")
            view = dict(raw_view)
        else:
            view = _artifact_child_view(video, tasks)
        view.setdefault("video_id", str(video.get("id") or ""))
        view.setdefault("duration_s", float(video.get("duration_s") or 0.0))
        child_views.append(view)
        children.append(_child_run_from_view(view, video=video, tenant_id=tenant_id))
        events_by_video[str(video.get("id") or "")] = list(view.get("events") or [])

    skipped_specs = [{
        "video_id": str(video.get("id") or ""),
        "duration_s": float(video.get("duration_s") or 0.0),
        "reason_zh": "未提交：超出多源并发/预算上限（已声明）",
        "reason_en": "not submitted: beyond the multi-source concurrency/budget cap (declared)",
    } for video in skipped]

    parent = multisource_mod.ParentRun(
        run_id=gen_id("a4"),
        children=tuple(children),
        merge_cost=dict(merge_cost or {}),
        review_cost=dict(review_cost or {}),
        status=("completed" if all(child.finished for child in children) else "running"),
        declared_skipped=tuple(skipped_specs),
    )
    try:
        merged = parent.merge()
    except Exception as exc:  # noqa: BLE001 - 合并失败不冒充一致；如实降级
        merged = {
            "overall_state": "insufficient_evidence",
            "counts": {"agree": 0, "conflict": 0, "insufficient_evidence": 0},
            "verdicts": [], "claims": [],
            "children": [child.to_dict() for child in children],
            "coverage": parent.coverage(),
            "cost": parent.cost_breakdown(),
            "declarations_zh": ["合并失败：结果按证据不足处理，不冒充一致"],
            "declarations_en": ["merge failed: treated as insufficient evidence, not agreement"],
            "merge_error": f"{type(exc).__name__}: {exc}",
            "merge_impl": "fallback_error",
        }
    else:
        merged["merge_impl"] = MIGRATION_MERGE_IMPL

    timezone = str(videos[0].get("timezone") or "UTC")
    timeline = timeline_mod.build_timeline(list(videos), events_by_video, timezone=timezone)
    gaps, unexplained = timeline_mod.coverage_gaps(list(videos), events_by_video)

    links: list[dict] = []
    search_status = ""
    if query.strip() and db is None:
        # 有 query 但没有 DB：检索不可用，不能说"没有检索到"。
        search_status = "unavailable"
    if query.strip() and db is not None:
        result = search_tools.search(
            db, settings, tenant_id=tenant_id, user_id=user_id, lang=lang,
            query=query, video_ids=[str(v.get("id")) for v in videos],
            time_range=time_range, top_k=30)
        search_status = str(result.get("status") or "")
        links = candidate_links_from_hits(result.get("hits") or [])

    failed_children = [child for child in children if child.status == "failed"]
    limitations: list[str] = []
    if any(not str(v.get("capture_time") or "") for v in videos):
        limitations.append("部分视频没有拍摄时间；时间线未做墙钟对齐。")
    if not any(events_by_video.get(str(v.get("id") or "")) for v in videos):
        limitations.append("没有已分析产物；时间线为空，不代表没有异常。")
    if not links:
        limitations.append("没有检索到跨视频外观相似候选；这不等于不存在关联。")
    if search_status == "unavailable":
        limitations.append("检索服务不可用；候选关联为空是因为不可用，不是没有结果。")
    for child in failed_children:
        limitations.append(
            f"子勘查 {child.video_id} 失败（{child.error_zh or '未给原因'}）；"
            "其未看时段计入失败覆盖，不抵消其它子勘查。")
    if skipped_specs:
        limitations.append(
            f"另有 {len(skipped_specs)} 段视频因并发/预算上限未提交，已计入未看覆盖。")
    limitations.append(
        "A4 迁移状态：外层 for-each 与三态合并已完成；单视频执行器仍为"
        f"{'注入执行器' if run_child is not None else '只读产物骨架'}，未接 run_once 真实执行。")

    dossier = composer.compose_dossier(
        timeline=timeline.get("entries") or [],
        candidate_links=links,
        coverage_gaps=gaps,
        unexplained_periods=unexplained,
        scope={"video_ids": [str(v.get("id")) for v in videos],
               "time_range": time_range, "query": query},
        limitations=limitations,
    )
    dossier["alignment"] = {
        "status": timeline.get("alignment"),
        "assumptions": timeline.get("assumptions") or [],
    }
    dossier["search_status"] = search_status or "not_requested"
    dossier["children"] = merged.get("children") or [child.to_dict() for child in children]
    dossier["merge"] = merged
    dossier["migration"] = migration_block(executor=executor, submitted=len(submitted),
                                           skipped=len(skipped_specs))
    dossier["execution_mode"] = "for_each_dossier_view"
    # T103/FR-076：标注跟着产物走；T073 迁移未完成（真实执行器未接线），保留该标注。
    dossier.update(consistency_label())
    dossier["videos"] = [{
        "video_id": v.get("id"), "name": v.get("name"),
        "duration_s": v.get("duration_s"), "camera_id": v.get("camera_id") or "",
        "site_id": v.get("site_id") or "", "capture_time": v.get("capture_time") or "",
        "submitted": str(v.get("id")) in {str(item.get("id")) for item in submitted},
    } for v in videos]

    status = "ok"
    reason = ""
    if not submitted or all(child.status == "failed" for child in children):
        status = "degraded"
        reason = "all_children_failed"
    return {
        "status": status,
        **({"reason": reason} if reason else {}),
        "dossier": dossier,
        "timeline": timeline,
        "children": merged.get("children") or [child.to_dict() for child in children],
        "merge": merged,
        "migration": dossier["migration"],
        "execution_mode": "for_each_dossier_view",
        **consistency_label(),
    }
