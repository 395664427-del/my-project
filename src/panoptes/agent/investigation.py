"""多视频/多摄像头调查（011 FR-045–049；033 T073 A4 迁移 + T-20261110-03 真实执行器；
055 T026–T028 有界并行 + 每源 effort 分桶 + 缓存审计 + A4 案卷自动融合）。

**迁移状态（如实）**：`investigate` 是 **外层有界并行 for-each + 三态合并 + dossier 视图**：

```
videos ──bounded gather（Semaphore(effort.max_parallel_children)）──▶ child（单视频账本/覆盖/claims）
                        │
                        └─ merge_sources（agree/conflict/insufficient_evidence）
                              │
                              └─ compose_dossier（只作输出格式，不再产生判断）
                                    │
                                    └─ 多视频时：fuse_region_events（确定性零模型）
                                          → V35 + build_region_dossier（加法字段 region_dossier）
```

并发是 effort 投影维度（medium=1 串行诚实/high=2/max=4），不是第二执行循环：
同步入口经 asyncio.run + to_thread 桥接注入的同一子执行器；实际并发峰值与
排队位置逐源落审计（scheduling/child view）。每源按各自时长独立分桶投影预算，
区域墙钟=逐源投影之和/并行折减（投影 provisional，非实测）；成本双账
（模型+本地）未知维度保持 null。

生产路径由 `core.handle_turn` / `agent_api` 注入真实 `run_child`
（`multi_video.child_view_from_reply`，内部调用与单视频相同的 Video Agent Loop），
`executor_name="video_agent_loop"`；此时产物标 `unified_video_loop`。
默认执行器仍只读既有分析产物（`artifacts_only_skeleton`）——那是模型/运行时不可用
时的诚实回退，必须保留 `bypass_pending_migration` 标注，不得说成"真实子勘查已执行"。

**边界**：不做身份确认或责任认定；没有已分析产物时如实写"没有已分析事件"，不把
"没有分析"当成"没有异常"。区域融合零模型调用、不产身份结论；跨问题零重算
冷建档复用属 047，不在此宣称。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ..platform import repo
from ..platform.config import PlatformSettings
from ..platform.db import Database
from ..platform.security import gen_id
from . import composer, effort as effort_mod, search_tools, timeline as timeline_mod
from .loop import coverage as coverage_mod
from .loop import multisource as multisource_mod


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh, "en": en}


#: T103/FR-076：A4 迁移完成前，只读产物回退必须自带口径标注。
#: T-20261110-03 起，真实子执行器已接同一 Video Agent Loop；只有回退到
#: `artifacts_only_skeleton` 时才保留这个标注（contract 测试也依赖该常量）。
EXECUTION_CONSISTENCY = "bypass_pending_migration"
EXECUTION_CONSISTENCY_NOTE = _localized(
    "A4 已改为外层 for-each + 三态合并（dossier 仅作输出格式），但本轮没有真实子执行器"
    "（模型/运行时不可用），只读既有分析产物：迁移未完成，执行口径仍不一致，保留此标注。",
    "A4 now runs as an outer for-each plus tri-state merge (dossier is output only), but "
    "this run had no real child executor (model/runtime unavailable) and only read existing "
    "artifacts: migration is not complete, the execution semantics still differ, so this "
    "label remains.",
)

#: T-20261110-03：真实子执行器已接同一循环时的口径标注。
EXECUTION_CONSISTENCY_UNIFIED = "unified_video_loop"
EXECUTION_CONSISTENCY_UNIFIED_NOTE = _localized(
    "A4 的每个子勘查都由同一条 Video Agent Loop 真实执行（粗看→定位→精看），"
    "父级只做三态合并、统一时间线与 dossier 输出；不再保留第二套执行体。",
    "Every A4 child run is executed by the same Video Agent Loop (coarse → locate → "
    "fine), and the parent only performs tri-state merge, a unified timeline and dossier "
    "output; there is no second executor.",
)

#: T073 迁移状态（与 execution_consistency 分开：一个说“口径是否一致”，一个说“做到哪”）。
MIGRATION_STATUS = "for_each_skeleton"
MIGRATION_STATUS_WIRED = "for_each_loop_wired"
MIGRATION_MERGE_IMPL = "loop.multisource.merge_sources"

#: 默认单视频执行器名（只读既有产物，不调模型）。
EXECUTOR_ARTIFACTS = "artifacts_only_skeleton"
#: 注入执行器名（测试/上层自定义，未必是真实循环）。
EXECUTOR_INJECTED = "injected"
#: T-20261110-03：真实子执行器（同一 Video Agent Loop）。
EXECUTOR_AGENT_LOOP = "video_agent_loop"


def consistency_label(*, real_executor: bool = False) -> dict:
    """A4 口径标注（T103/FR-076）：调用方原样并入响应/产物，不得只写在文档里。"""
    if real_executor:
        return {
            "execution_consistency": EXECUTION_CONSISTENCY_UNIFIED,
            "execution_consistency_note": dict(EXECUTION_CONSISTENCY_UNIFIED_NOTE),
        }
    return {
        "execution_consistency": EXECUTION_CONSISTENCY,
        "execution_consistency_note": dict(EXECUTION_CONSISTENCY_NOTE),
    }


def migration_block(*, executor: str, submitted: int, skipped: int,
                    real_executor_wired: bool = False) -> dict:
    """T073 迁移完成度（诚实的骨架声明，不是"已迁移完成"）。"""
    if real_executor_wired:
        return {
            "status": MIGRATION_STATUS_WIRED,
            "execution_mode": "for_each_video_agent_loop",
            "merge_impl": MIGRATION_MERGE_IMPL,
            "executor": executor,
            "for_each_wired": True,
            "merge_wired": True,
            "real_executor_wired": True,
            "children_submitted": submitted,
            "children_skipped": skipped,
            "done_zh": [
                "外层 for-each：每个视频一条 ChildRun（独立账本/覆盖/claims/verifier_ref）",
                "每个 child 由同一条 Video Agent Loop 真实执行（工具轨迹 + 覆盖图 + 成本）",
                "三态合并与覆盖并集由 multisource 提供（本文件不重实现）",
                "dossier 只作输出格式，不再产生新判断",
            ],
            "pending_zh": [
                "没有多机位 GT；候选关联只做外观相似与时间线并列，不确认身份",
                "媒体内容哈希相同的副本会被标成非独立佐证，不据此宣称跨机位一致",
            ],
            "done_en": [
                "outer for-each: one ChildRun per video (independent ledger/coverage/claims/verifier_ref)",
                "each child is really executed by the same Video Agent Loop (tool trace + coverage + cost)",
                "tri-state merge and coverage union come from multisource (not re-implemented here)",
                "dossier is only an output format; it no longer produces new judgements",
            ],
            "pending_en": [
                "no multi-camera GT; candidate links only juxtapose appearance similarity and "
                "time, never identity",
                "byte-identical media copies are declared as non-independent evidence, so they "
                "cannot be used as cross-camera agreement",
            ],
        }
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
            "真实子执行器未接：默认只读既有产物，或注入的是非生产执行器",
            "因此 execution_consistency 标注保留为 bypass_pending_migration",
            "未接真实多机位素材/GT；多源 e2e 为合成输入",
        ],
        "done_en": [
            "outer for-each: one ChildRun per video (independent ledger/coverage/claims/verifier_ref)",
            "tri-state merge and coverage union come from multisource (not re-implemented here)",
            "dossier is only an output format; it no longer produces new judgements",
        ],
        "pending_en": [
            "the real child executor is not wired: the default reads existing artifacts, or "
            "the injected executor is not the production loop",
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


def _sanitize_view_claims(view: dict) -> None:
    """防御性净化子勘查 claim：库层 ``normalize_claim`` 是宪法 I 的入口门（必须严），
    但执行器偶发产出"需证据态却无证据"的 claim 时，整轮 dossier 不应 500。

    逐条试规整；失败的 claim 诚实降为 ``unknown``（保留 claim_id/claim_key 与双语说明），
    并把降级原因记进 ``view["claim_downgrades"]`` 供审计。绝不伪造证据，也不静默丢弃。
    """
    raw_claims = view.get("claims") or ()
    if not raw_claims:
        return
    cleaned: list[dict] = []
    downgrades: list[dict] = []
    for claim in raw_claims:
        if not isinstance(claim, Mapping):
            continue
        try:
            multisource_mod.normalize_claim(claim)
            cleaned.append(dict(claim))
            continue
        except multisource_mod.MultisourceError as exc:
            reason = str(exc)
        claim_id = str(claim.get("claim_id") or "")
        claim_key = str(claim.get("claim_key") or "cross_video_observation")
        note_zh = f"原结论被库层拒收（{reason}），按未知处理；不伪造证据。"
        note_en = f"original claim rejected by the library gate ({reason}); treated as unknown, no evidence fabricated."
        cleaned.append({
            "claim_id": claim_id or f"claim_{view.get('video_id', '')}_obs",
            "claim_key": claim_key or "cross_video_observation",
            "state": "unknown",
            "statement_zh": str(claim.get("statement_zh") or "") + " " + note_zh,
            "statement_en": str(claim.get("statement_en") or "") + " " + note_en,
            "evidence": [],
            "quote_zh": str(claim.get("quote_zh") or ""),
            "quote_en": str(claim.get("quote_en") or ""),
            "t_start": claim.get("t_start"),
            "t_end": claim.get("t_end"),
        })
        downgrades.append({"claim_id": claim_id, "reason": reason})
    view["claims"] = cleaned
    if downgrades:
        view["claim_downgrades"] = downgrades


def _child_run_from_view(view: Mapping[str, Any], *, video: Mapping[str, Any],
                         tenant_id: str) -> "multisource_mod.ChildRun":
    video_id = str(video.get("id") or "")
    if isinstance(view, dict):
        _sanitize_view_claims(view)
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
        started_at=str(view.get("started_at") or ""),
        finished_at=str(view.get("finished_at") or ""),
    )


def _video_content_hash(settings: PlatformSettings, video: Mapping[str, Any]) -> str:
    """媒体内容哈希：优先用 DB 已存值，缺失时读文件计算；失败返回空串（不编造）。

    大文件（>256MB）且 DB 没有哈希时不在这里整文件扫描：A4 请求不应为了
    重复检测读几 GB 媒体；返回空串，重复声明就不会出现（不会反向断言“不重复”）。
    """
    stored = str(video.get("sha256") or "").strip()
    if stored:
        return stored
    rel = str(video.get("rel_path") or "").strip()
    if not rel:
        return ""
    path = Path(str(getattr(settings, "var_dir", ""))) / rel
    if not path.is_file():
        return ""
    try:
        if path.stat().st_size > 256 * 1024 * 1024:
            return ""
    except OSError:
        return ""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def _duplicate_media_block(videos: Sequence[Mapping[str, Any]],
                           hashes: Mapping[str, str]) -> dict | None:
    """同一内容多份副本：候选关联不能当独立佐证（宪法 V）。"""
    groups: dict[str, list[str]] = {}
    for video in videos:
        video_id = str(video.get("id") or "")
        digest = str(hashes.get(video_id) or "")
        if video_id and digest:
            groups.setdefault(digest, []).append(video_id)
    duplicates = [
        {"sha256": digest, "video_ids": sorted(ids)}
        for digest, ids in groups.items() if len(ids) >= 2
    ]
    if not duplicates:
        return None
    duplicates.sort(key=lambda row: row["video_ids"])
    return {
        "duplicate_groups": duplicates,
        "independent_evidence": False,
        "declarations_zh": [
            "检测到媒体内容哈希相同的副本：这些视频不是相互独立的机位。" +
            "外观相似/时间线一致只能说明副本相同，不能作为跨机位一致或独立佐证。"
        ],
        "declarations_en": [
            "Byte-identical media copies were detected: these videos are not independent "
            "cameras. Appearance similarity or timeline agreement only reflects the copies "
            "and cannot be used as cross-camera agreement or independent evidence."
        ],
    }


# -- 055 T026：有界并行（effort 投影并发，零第二执行引擎） ------------------

def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _failed_child_view(video: Mapping[str, Any], exc: Exception) -> dict:
    """失败隔离（US3-AS2）：单路异常不拖垮其它子勘查；双语原因，不冒充成功。"""
    duration = float(video.get("duration_s") or 0.0)
    reason = f"{type(exc).__name__}: {exc}"[:300]
    return {
        "video_id": str(video.get("id") or ""),
        "status": "failed",
        "duration_s": duration,
        "coverage": coverage_mod.empty(duration),
        "claims": (),
        "cost": {},
        "events": [],
        "reason_code": "exception",
        "error_zh": f"子勘查异常：{reason}",
        "error_en": f"child investigation error: {reason}",
        "note_zh": "该路子勘查失败；其未看时段计入失败覆盖，不抵消其它路的覆盖与结论。",
        "note_en": ("This child investigation failed; its unseen spans count as failed coverage "
                    "and do not cancel other sources' coverage or findings."),
    }


def _execute_child_isolated(video: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]],
                            run_child: Callable | None) -> dict:
    """单源执行 + 失败隔离：任何异常落成 failed child view，不抛给兄弟源。"""
    try:
        if run_child is not None:
            raw_view = run_child(video, tasks)
            if not isinstance(raw_view, Mapping):
                raise ValueError("run_child 必须返回 child view 映射")
            view = dict(raw_view)
        else:
            view = _artifact_child_view(video, tasks)
    except Exception as exc:  # noqa: BLE001 - 失败隔离是规格要求（US3-AS2）
        return _failed_child_view(video, exc)
    view.setdefault("video_id", str(video.get("id") or ""))
    view.setdefault("duration_s", float(video.get("duration_s") or 0.0))
    return view


def _annotate_view_schedule(view: dict, *, position: int, parallel_cap: int,
                            queue_wait_s: float, wall_s: float,
                            started_at: str, finished_at: str) -> None:
    view["queue_position"] = position
    view["parallel_cap"] = parallel_cap
    view["queue_wait_s"] = round(max(0.0, queue_wait_s), 3)
    view["child_wall_s"] = round(max(0.0, wall_s), 3)
    view.setdefault("started_at", started_at)
    view.setdefault("finished_at", finished_at)


def _run_children_bounded(submitted: Sequence[Mapping[str, Any]],
                          tasks: Sequence[Mapping[str, Any]],
                          run_child: Callable | None, *,
                          parallel_cap: int, effort: str) -> tuple[list[dict], dict]:
    """055 T026（FR-011）：``asyncio.Semaphore(max_parallel_children)`` 下有界 gather。

    A4 是同步入口（平台经 run_in_threadpool 调用）：用 ``asyncio.run`` +
    ``asyncio.to_thread`` 桥接同步 ``run_child``，**不新建第二执行引擎**——
    子执行器仍是注入的同一循环（生产 ``video_agent_loop`` / 会话内核）。
    实际并发峰值、排队位置与等待/执行墙钟逐源落审计（scheduling/child view）。
    若调用方已在事件循环内（非生产路径），诚实降级串行并声明，不嵌套第二循环。
    """
    scheduling: dict[str, Any] = {
        "mode": "bounded_gather",
        "bridge": "asyncio.run+to_thread",
        "effort": effort,
        "parallel_cap": parallel_cap,
        "peak_concurrency": 0,
        "serial_fallback": False,
        "queue": [],
        "note_zh": ("子勘查在 effort 投影的 max_parallel_children 信号量下有界并行；"
                    "排队位置/等待/实际并发可审计。并发是投影维度，不是第二执行循环。"),
        "note_en": ("Children run under a bounded asyncio.Semaphore projected from effort "
                    "(max_parallel_children); queue position/wait/observed peak concurrency are "
                    "auditable. Concurrency is a projection axis, not a second execution loop."),
    }
    if not submitted:
        return [], scheduling

    async def _gather() -> tuple[list[tuple[int, dict]], int]:
        sem = asyncio.Semaphore(parallel_cap)
        active = 0
        peak = 0

        async def _one(position: int, video: Mapping[str, Any]) -> tuple[int, dict]:
            nonlocal active, peak
            queued_mono = time.monotonic()
            async with sem:
                active += 1
                peak = max(peak, active)
                started_mono = time.monotonic()
                started_at = _utc_now()
                try:
                    view = await asyncio.to_thread(
                        _execute_child_isolated, video, tasks, run_child)
                finally:
                    active -= 1
                finished_mono = time.monotonic()
                finished_at = _utc_now()
            _annotate_view_schedule(
                view, position=position, parallel_cap=parallel_cap,
                queue_wait_s=started_mono - queued_mono,
                wall_s=finished_mono - started_mono,
                started_at=started_at, finished_at=finished_at)
            return position, view

        results = await asyncio.gather(*(_one(i, v) for i, v in enumerate(submitted)))
        return list(results), peak

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        results, peak = asyncio.run(_gather())
    else:
        scheduling["serial_fallback"] = True
        scheduling["bridge"] = "running_loop_serial_fallback"
        scheduling["note_zh"] += "（调用方已在事件循环内：本轮诚实降级串行。）"
        scheduling["note_en"] += (" (caller already inside an event loop: this run honestly "
                                  "degrades to serial.)")
        results = []
        for position, video in enumerate(submitted):
            started_mono = time.monotonic()
            started_at = _utc_now()
            view = _execute_child_isolated(video, tasks, run_child)
            finished_mono = time.monotonic()
            _annotate_view_schedule(
                view, position=position, parallel_cap=parallel_cap,
                queue_wait_s=0.0, wall_s=finished_mono - started_mono,
                started_at=started_at, finished_at=_utc_now())
            results.append((position, view))
        peak = 1
    results.sort(key=lambda item: item[0])
    views = [view for _, view in results]
    scheduling["peak_concurrency"] = peak
    scheduling["queue"] = [{
        "video_id": str(view.get("video_id") or ""),
        "queue_position": view.get("queue_position"),
        "queue_wait_s": view.get("queue_wait_s"),
        "child_wall_s": view.get("child_wall_s"),
        "started_at": view.get("started_at"),
        "finished_at": view.get("finished_at"),
        "status": str(view.get("status") or ""),
    } for view in views]
    return views, scheduling


# -- 055 T027/FR-014：成本双账（模型 + 本地；未知 null，不以 0 冒充） ---------

def _cost_dim(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _region_cost_account(child_views: Sequence[Mapping[str, Any]], *,
                         parent_wall_s: float, parent_cpu_s: float,
                         merge_cost: Mapping[str, Any] | None,
                         review_cost: Mapping[str, Any] | None) -> dict:
    """父 + 每子双账：模型调用/token 与本地 cpu_s/wall_s/decoded_frames 分列。

    子墙钟用本轮实测（child_wall_s）；子 CPU 秒无法按线程归属时保持 null。
    父墙钟/CPU 秒为整轮实测（process_time 含本进程子线程）；父合并/复核是
    确定性零模型调用，calls 缺省按已知 0 计，token 未知保持 null。
    """
    children: list[dict] = []
    for view in child_views:
        cost = view.get("cost") if isinstance(view.get("cost"), Mapping) else {}
        wall_s = _cost_dim(view.get("child_wall_s"))
        if wall_s is None:
            wall_ms = _cost_dim(cost.get("wall_ms"))
            wall_s = None if wall_ms is None else round(wall_ms / 1000.0, 3)
        children.append({
            "source_id": str(view.get("video_id") or ""),
            "account": {
                "model_calls": _cost_dim(cost.get("calls", cost.get("model_calls"))),
                "input_tokens": _cost_dim(cost.get("input_tokens")),
                "output_tokens": _cost_dim(cost.get("output_tokens")),
                "cpu_s": _cost_dim(cost.get("cpu_s")),
                "wall_s": wall_s,
                "decoded_frames": _cost_dim(cost.get("decoded_frames", view.get("decoded_frames"))),
                "storage_bytes": _cost_dim(cost.get("storage_bytes")),
                "balance_state": "unknown",
            },
        })
    merge = merge_cost if isinstance(merge_cost, Mapping) else {}
    review = review_cost if isinstance(review_cost, Mapping) else {}
    parent_calls = int(_cost_dim(merge.get("calls", merge.get("model_calls"))) or 0) + int(
        _cost_dim(review.get("calls", review.get("model_calls"))) or 0)
    in_tokens = [_cost_dim(merge.get("input_tokens")), _cost_dim(review.get("input_tokens"))]
    out_tokens = [_cost_dim(merge.get("output_tokens")), _cost_dim(review.get("output_tokens"))]
    parent = {
        "model_calls": parent_calls,
        "input_tokens": None if any(v is None for v in in_tokens) else sum(in_tokens),
        "output_tokens": None if any(v is None for v in out_tokens) else sum(out_tokens),
        "cpu_s": round(float(parent_cpu_s), 3),
        "wall_s": round(float(parent_wall_s), 3),
        "decoded_frames": None,
        "storage_bytes": None,
        "balance_state": "unknown",
    }
    return {
        "parent": parent,
        "children": children,
        "queue_wall_s": round(sum(float(v.get("queue_wait_s") or 0.0) for v in child_views), 3),
        "note_zh": "成本双账：模型调用/token 与本地计算分列；未知维度保持 null，不以 0 冒充。",
        "note_en": ("Dual cost account: model calls/tokens and local compute are separate; unknown "
                    "dimensions stay null and are never faked as zero."),
    }


# -- 055 T028：子勘查缓存复用审计（显式七项指纹 + 命中声明） ------------------

def _cache_reuse_audit(video: Mapping[str, Any], view: Mapping[str, Any], *,
                       content_hash: str, model_profile_id: str) -> dict:
    """逐源缓存审计：执行器已声明 CacheLookup 则验证透传；否则如实 not_declared。

    无论哪种情况都附**显式七项指纹**（child_fingerprint：timebase_version/
    model_profile_id/criteria_version/prompt_version 摆明），供后续获取与审计
    对齐。不伪造命中；跨问题零重算冷建档复用属 047，不在此宣称。
    """
    from ..media import frame_cache

    fingerprint = frame_cache.child_fingerprint(
        source_id=str(video.get("id") or ""),
        content_hash=str(content_hash or ""),
        timebase_version=str(video.get("timebase_version") or "legacy-unverified"),
        model_profile_id=str(model_profile_id or view.get("model") or "") or None,
        kind="frames.extract",
    )
    declared = view.get("cache_lookups")
    if isinstance(declared, (list, tuple)) and declared:
        lookups = [dict(item) for item in declared if isinstance(item, Mapping)][:64]
        hits = sum(1 for item in lookups
                   if item.get("status") == "match"
                   and item.get("reason_code") == "fingerprint_match"
                   and not item.get("changed_items"))
        return {
            "status": "declared_by_executor",
            "hit_count": hits,
            "lookups": lookups,
            "fingerprint": fingerprint,
            "declaration_zh": f"执行器声明了 {len(lookups)} 次缓存判定，其中复用命中 {hits} 次（以七项指纹一致为准）。",
            "declaration_en": (f"The executor declared {len(lookups)} cache lookup(s), {hits} reuse "
                               "hit(s) (seven-item fingerprint match only)."),
        }
    return {
        "status": "not_declared",
        "reason_code": "executor_did_not_declare_cache_lookups",
        "hit_count": 0,
        "reusable": False,
        "fingerprint": fingerprint,
        "declaration_zh": "该子执行器未声明帧缓存判定：本轮不作复用宣称（附显式七项指纹供审计）。",
        "declaration_en": ("This child executor declared no frame-cache lookups: no reuse claim is "
                           "made for this run (explicit seven-item fingerprint attached for audit)."),
    }


# -- 055 A4 案卷自动融合：两轨输入装配（确定性，零模型调用） ------------------

#: 测量轨 artifact 文件名 → 归约器 kind（与 region_fusion 契约一致）。
_MEASUREMENT_ARTIFACTS: tuple[tuple[str, str], ...] = (
    ("ledger.json", "zone_ledger"),
    ("station.json", "station_scan"),
    ("run_log.json", "run_log_summary"),
)
#: 单 artifact 读入上限：超大文件不整读进融合（声明跳过，不静默）。
_ARTIFACT_MAX_BYTES = 16 * 1024 * 1024


_NEGATIVE_MARKERS = ("未发现", "没有发现", "无异常", "未见异常", "没有异常",
                     "未检测到", "不存在异常", "no anomaly", "no abnormality", "none found",
                     "nothing unusual", "no suspicious")


def _is_negative_observation(claim: Mapping[str, Any]) -> bool:
    """058 P0-E：保守识别纯阴性观察（查过但明确未发现异常，且无判别式测量）。

    阴性发现进覆盖声明，不落融合事件（不拿「未发现」冒充事件，审计坐实旧 bug）。
    含测量或 confirmed 态一律不排除（有正证据）；文本匹配保守，误判风险已在 validation 声明。
    """
    if str(claim.get("state") or "") == "confirmed":
        return False
    measurement = claim.get("measurement")
    if isinstance(measurement, Mapping) and measurement:
        return False
    quote = (str(claim.get("quote_zh") or "") + " " + str(claim.get("quote_en") or "")).lower()
    if not quote.strip():
        return False
    return any(marker in quote for marker in _NEGATIVE_MARKERS)


def _semantic_track_from_views(child_views: Sequence[Mapping[str, Any]], group_id: str = "") -> list[dict]:
    """子勘查 claim → 有界语义轨视图（FR-026：每源 ≤12 claim、每 claim ≤12 帧引用）。

    只搬 claim 的结论/原话/窗口引用，不搬原始 ToolMessage/帧载荷。
    ``unknown`` 态映射为 ``unreviewed``（融合三态词表）；缺 event_type 的
    观察 claim 用 A4 既有词汇 ``observation``（未定性取证观察，不是事件定性）。
    """
    track: list[dict] = []
    # 058 P0-E：区域调查各源 claim 共享区域 subject_key（同区域观察聚类为候选，
    # 非身份确认；confirmed 仍需三元组+独立证据）。无 group_id 时退回逐源 claim_id，不假聚类。
    shared_subject = f"region:{group_id}" if str(group_id or "").strip() else ""
    for view in child_views:
        source_id = str(view.get("video_id") or "")
        if not source_id:
            continue
        claims: list[dict] = []
        for claim in (view.get("claims") or ())[:12]:
            if not isinstance(claim, Mapping):
                continue
            claim_id = str(claim.get("claim_id") or "")
            if not claim_id:
                continue
            if _is_negative_observation(claim):
                continue  # 058 P0-E：纯阴性观察进覆盖声明，不落融合事件
            state = str(claim.get("state") or "")
            status = state if state in ("confirmed", "suspected", "unreviewed") else "unreviewed"
            quotes = [str(claim.get("quote_zh") or "").strip(),
                      str(claim.get("quote_en") or "").strip()]
            frames: list[dict] = []
            for evidence in (claim.get("evidence") or ())[:12]:
                if not isinstance(evidence, Mapping):
                    continue
                if evidence.get("t_start") is None or evidence.get("t_end") is None:
                    continue
                frames.append({
                    "t_start": float(evidence["t_start"]),
                    "t_end": float(evidence["t_end"]),
                    "kind": str(evidence.get("kind") or "observed_window"),
                })
            entry: dict[str, Any] = {
                "claim_id": claim_id,
                "event_type": str(claim.get("event_type") or "observation"),
                "status": status,
                "subject_key": str(claim.get("subject_key") or shared_subject or claim_id),
                "subject_key_kind": str(claim.get("subject_key_kind")
                                        or ("zone_region" if shared_subject else "track_local")),
                "t_start": claim.get("t_start"),
                "t_end": claim.get("t_end"),
                "model_quotes": [q for q in quotes if q],
                "frames": frames,
            }
            measurement = claim.get("measurement")
            if isinstance(measurement, Mapping) and measurement:
                entry["measurement"] = dict(measurement)
            claims.append(entry)
        track.append({
            "source_id": source_id,
            "child_investigation_id": str(view.get("child_investigation_id") or ""),
            "claims": claims,
        })
    return track


def _negative_findings_from_views(child_views: Sequence[Mapping[str, Any]]) -> list[dict]:
    """058 P0-E：纯阴性观察（查过未发现异常）收集为覆盖声明，不冒充融合事件。"""
    findings: list[dict] = []
    for view in child_views:
        source_id = str(view.get("video_id") or "")
        for claim in (view.get("claims") or ()):
            if isinstance(claim, Mapping) and _is_negative_observation(claim):
                findings.append({
                    "source_id": source_id,
                    "quote_zh": str(claim.get("quote_zh") or ""),
                    "quote_en": str(claim.get("quote_en") or ""),
                    "t_start": claim.get("t_start"),
                    "t_end": claim.get("t_end"),
                })
    return findings


def _measurement_track_from_tasks(tasks: Sequence[Mapping[str, Any]],
                                  submitted_ids: set[str]) -> tuple[list[dict], list[str]]:
    """逐源任务 artifact → 测量轨（zone ledger / station scan / run_log summary）。

    只读已提交源的既有产物（零模型、零重跑）；同 (源, kind) 取最新一条；
    超大/坏文件跳过并声明，不静默。
    """
    artifacts: list[dict] = []
    notes: list[str] = []
    seen: set[tuple[str, str]] = set()
    for task in tasks:
        video_id = str(task.get("video_id") or "")
        if video_id not in submitted_ids:
            continue
        run_dir_raw = str(task.get("run_dir") or "")
        if not run_dir_raw:
            continue
        run_dir = Path(run_dir_raw)
        for filename, kind in _MEASUREMENT_ARTIFACTS:
            key = (video_id, kind)
            if key in seen:
                continue
            path = run_dir / filename
            if not path.is_file():
                continue
            try:
                if path.stat().st_size > _ARTIFACT_MAX_BYTES:
                    notes.append(f"{video_id}:{filename} 超过 16MB 未读入融合（已声明）")
                    continue
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            seen.add(key)
            artifact: dict[str, Any] = {"source_id": video_id, "kind": kind, "payload": payload}
            if payload.get("tile_grid") is not None:
                artifact["tile_grid"] = payload["tile_grid"]
            artifacts.append(artifact)
    return artifacts, notes


def _region_context(db: Database | None, *, tenant_id: str, user_id: str,
                    videos: Sequence[Mapping[str, Any]]) -> tuple[dict, str, dict | None]:
    """读 V35 时钟标定 + 区域组/拓扑边（双收窄；读不到按未知/无拓扑，不伪造）。"""
    calibrations: dict[str, dict] = {}
    group_id = ""
    topology: dict | None = None
    if db is None:
        return calibrations, group_id, topology
    for video in videos:
        video_id = str(video.get("id") or "")
        try:
            cal = repo.latest_clock_calibration(
                db, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
        except Exception:  # noqa: BLE001 - 读不到标定按未知对齐（诚实）
            cal = None
        if cal:
            calibrations[video_id] = cal
    submitted_ids = {str(v.get("id") or "") for v in videos}
    try:
        groups = repo.list_region_groups(db, tenant_id=tenant_id, user_id=user_id)
    except Exception:  # noqa: BLE001
        groups = []
    for group in groups:
        gid = str(group.get("group_id") or "")
        if not gid:
            continue
        try:
            cameras = repo.list_region_cameras(
                db, tenant_id=tenant_id, user_id=user_id, group_id=gid)
        except Exception:  # noqa: BLE001
            continue
        members = {str(c.get("video_id") or "") for c in cameras}
        if len(members & submitted_ids) < 2:
            continue
        group_id = gid
        try:
            edges = repo.list_topology_edges(
                db, tenant_id=tenant_id, user_id=user_id, group_id=gid)
        except Exception:  # noqa: BLE001
            edges = []
        camera_ids = {str(c.get("camera_id") or "") for c in cameras if c.get("camera_id")}
        camera_ids |= {str(v.get("camera_id") or v.get("id") or "") for v in videos}
        topology = {
            "cameras": sorted(cid for cid in camera_ids if cid),
            "edges": [{
                "from_camera": e.get("from_camera"),
                "to_camera": e.get("to_camera"),
                "min_pass_s": e.get("min_pass_s"),
                "max_pass_s": e.get("max_pass_s"),
                "confidence": e.get("confidence", 0.8),
            } for e in edges],
        }
        break
    return calibrations, group_id, topology


def _region_fusion_block(db: Database | None, *, tenant_id: str, user_id: str,
                         submitted: Sequence[Mapping[str, Any]],
                         skipped_specs: Sequence[Mapping[str, Any]],
                         children: Sequence["multisource_mod.ChildRun"],
                         child_views: Sequence[Mapping[str, Any]],
                         tasks: Sequence[Mapping[str, Any]],
                         media_hashes: Mapping[str, str],
                         investigation_id: str, lang: str,
                         cost_account: Mapping[str, Any]) -> dict:
    """A4 案卷自动融合（055 US5 接线）：compose_dossier 后确定性融合 + 区域案卷。

    两轨输入：语义轨 = 子勘查有界 claim 视图；测量轨 = 逐源任务 artifact（若可得）。
    经**既有** ``fuse_region_events``（零模型调用）落 V35（db 存在时，双收窄），
    再经 ``build_region_dossier`` 出只读区域案卷。不建第二事实源/权威 Writer。
    """
    from .session.multisource import source_specs_from_videos
    from .session.region_fusion import build_region_dossier, fuse_region_events
    from .session.region_timeline import build_region_timeline

    calibrations, group_id, topology = _region_context(
        db, tenant_id=tenant_id, user_id=user_id, videos=submitted)
    specs = source_specs_from_videos(
        submitted, calibrations=calibrations, topology_ref=group_id or None)
    inv_id = str(investigation_id or "").strip()
    derived_id = not inv_id
    if not inv_id:
        digest = hashlib.sha256(
            f"{tenant_id}|{user_id}|{','.join(sorted(str(v.get('id') or '') for v in submitted))}"
            .encode("utf-8")).hexdigest()[:20]
        inv_id = f"inv_a4_{digest}"
    if db is not None and derived_id:
        # 同一源集合的 A4 重跑：旧融合结论标 stale（版本+1，不改写历史审计，
        # 宪法 XII）；新融合另落新行。显式传入会话 id 时不越权标 stale。
        try:
            repo.mark_fused_events_stale(
                db, tenant_id=tenant_id, user_id=user_id, investigation_id=inv_id)
        except Exception:  # noqa: BLE001 - 标记失败不阻断融合；落库仍双收窄
            pass
    semantic_track = _semantic_track_from_views(child_views, group_id=group_id)
    submitted_ids = {str(v.get("id") or "") for v in submitted}
    measurement_track, artifact_notes = _measurement_track_from_tasks(tasks, submitted_ids)
    inputs = {
        "sources": list(specs),
        "measurement_track": measurement_track,
        "semantic_track": semantic_track,
        "topology": topology,
        "investigation_id": inv_id,
        "group_id": group_id,
        "unsubmitted_sources": [{"source_id": str(row.get("video_id") or "")}
                                for row in skipped_specs],
        "source_failures": [{"source_id": child.video_id,
                             "reason_zh": child.error_zh, "reason_en": child.error_en}
                            for child in children if child.status == "failed"],
    }
    fusion = fuse_region_events(inputs, tenant_id=tenant_id, user_id=user_id, db=db)
    timeline_sources = [{
        "source_id": str(v.get("id") or ""),
        "camera_id": str(v.get("camera_id") or ""),
        "capture_time": str(v.get("capture_time") or ""),
        "timezone": str(v.get("timezone") or "UTC"),
        "duration_s": float(v.get("duration_s") or 0.0),
        "content_hash": str(media_hashes.get(str(v.get("id") or ""), "")),
    } for v in submitted]
    region_timeline = build_region_timeline(timeline_sources, calibrations)
    per_source: list[dict] = []
    for child in children:
        status = ("completed" if child.status == "completed"
                  else "failed" if child.status == "failed" else "partial")
        row: dict[str, Any] = {
            "source_id": child.video_id,
            "partitions": child.coverage_partition,
            "status": status,
        }
        if status == "failed":
            row["failure_declaration_zh"] = child.error_zh
            row["failure_declaration_en"] = child.error_en
        per_source.append(row)
    coverage = {"per_source": per_source, "region_gaps": [], "unexplained_periods": [],
                "negative_findings": _negative_findings_from_views(child_views)}
    region_dossier = build_region_dossier(
        fusion, region_timeline.get("items") or [], coverage, cost_account,
        lang=lang if lang in ("zh", "en") else "zh")
    return {
        "region_dossier": region_dossier,
        "region_fusion": {
            "investigation_id": inv_id,
            "group_id": group_id,
            "fused_event_count": len(fusion.get("fused_events") or []),
            "model_calls": int(fusion.get("model_calls") or 0),
            "measurement_artifacts": len(measurement_track),
            "semantic_sources": len(semantic_track),
            "persistence": fusion.get("persistence"),
            "artifact_notes_zh": artifact_notes,
            "artifact_notes_en": [
                note.replace("超过 16MB 未读入融合（已声明）",
                             "exceeds 16MB and was not read into fusion (declared)")
                for note in artifact_notes],
        },
        "region_timeline": region_timeline,
    }


def investigate(db: Database | None, settings: PlatformSettings, *, tenant_id: str,
                user_id: str, video_ids: list[str], query: str = "", lang: str = "zh",
                time_range: dict | None = None,
                videos: Sequence[Mapping[str, Any]] | None = None,
                run_child: Callable[[Mapping[str, Any], Sequence[Mapping[str, Any]]], Mapping]
                | None = None,
                executor_name: str = "",
                max_children: int | None = None,
                merge_cost: Mapping[str, Any] | None = None,
                review_cost: Mapping[str, Any] | None = None,
                effort: str = "",
                investigation_id: str = "",
                model_profile_id: str = "") -> dict:
    """A4 dossier 视图：外层**有界并行** for-each 跑子勘查，三态合并后只做输出格式。

    参数（新增的都是**可选**、平台 API 不传）：
    - `videos`：调用方已鉴权/已筛选的视频行；不传时按 `repo.list_videos` 读取；
    - `run_child(video, tasks) -> child_view`：单视频执行器；不传时用只读产物的
      `artifact` 执行器（模型/运行时不可用时的诚实回退）；
    - `executor_name`：执行器口径。生产真实循环传 `video_agent_loop`；测试注入
      合成执行器时留空（按 `injected` 记，仍标口径不一致）；
    - `max_children`：提交上限（默认读 `settings.max_children`，062 起 16；兜底
      `multisource.MAX_CHILDREN`），超出部分按
      "未提交"计入覆盖并集（FR-077/080）；
    - `merge_cost` / `review_cost`：父成本分列输入；
    - `effort`：055 T026/T027 投入度（medium/high/max，缺省 high）。并发上限由
      `effort.max_parallel_children` 投影（medium=1 串行诚实/high=2/max=4），
      每源按各自时长独立分桶投影预算；不是硬编码意图分支；
    - `investigation_id`：区域融合落 V35 用的勘查 id（调用方有会话 id 时传入，
      chat 的 `_region_dossier_summary` 按同 id 读持久融合事件）；缺省按
      tenant+user+源集合派生确定性 id；
    - `model_profile_id`：子勘查缓存审计的显式模型档案指纹项（可选）。
    """
    # 062：默认 cap 读平台设置（PANOPTES_MAX_CHILDREN，默认 16）；库常量兜底。
    # 显式 max_children 参数优先（测试/调用方口径不变）。
    default_cap = int(getattr(settings, "max_children", 0) or multisource_mod.MAX_CHILDREN)
    cap = default_cap if max_children is None else int(max_children)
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
    # 稳定段号（容器多视频实测缺陷修复）：按用户请求/附件顺序重排，而非 DB 返回顺序；
    # 并给每段注入 1-based source_ordinal，供 child_goal/时间线/dossier 统一编号，
    # 使"第 N 段"始终绑定附件第 N 个视频，不随子勘查执行/完成顺序漂移。
    if video_ids:
        _order = {str(item): i for i, item in enumerate(video_ids) if str(item)}
        videos = sorted(videos, key=lambda v: _order.get(str(v.get("id")), len(_order)))
    videos = [{**dict(v), "source_ordinal": i + 1} for i, v in enumerate(videos)]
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
    executor = str(executor_name or "").strip() or (
        EXECUTOR_INJECTED if run_child is not None else EXECUTOR_ARTIFACTS)
    real_executor_wired = (run_child is not None and executor == EXECUTOR_AGENT_LOOP)
    consistency = consistency_label(real_executor=real_executor_wired)
    media_hashes = {
        str(video.get("id") or ""): _video_content_hash(settings, video)
        for video in videos
    }
    duplicate_media = _duplicate_media_block(videos, media_hashes)

    # 055 T027：每源按各自时长独立分桶投影（不平均摊派）；并发上限是 effort
    # 投影维度（max_parallel_children），区域墙钟=逐源投影之和/并行折减。
    effort_level = effort_mod.normalize_effort(effort)
    region_projection = effort_mod.project_region_effort(
        effort_level,
        [{"source_id": str(v.get("id") or ""),
          "duration_s": float(v.get("duration_s") or 0.0)} for v in submitted],
        source="a4_region", settings=settings,
        task_concurrency=int(getattr(settings, "task_concurrency", 1) or 1),
        tenant_concurrency=int(getattr(settings, "tenant_concurrency", 2) or 2),
    )
    parallel_cap = max(1, int(region_projection["parallel_cap"]))

    # 055 T026：串行 for-each → Semaphore(effort 投影) 下有界 gather；
    # 失败隔离、排队位置与实际并发峰值逐源可审计。桥接不新建第二执行引擎。
    parent_wall_start = time.monotonic()
    parent_cpu_start = time.process_time()
    child_views, scheduling = _run_children_bounded(
        submitted, tasks, run_child, parallel_cap=parallel_cap, effort=effort_level)
    parent_wall_s = round(time.monotonic() - parent_wall_start, 3)
    parent_cpu_s = round(time.process_time() - parent_cpu_start, 3)

    children: list[multisource_mod.ChildRun] = []
    events_by_video: dict[str, list[dict]] = {}
    cache_audits: dict[str, dict] = {}
    for video, view in zip(submitted, child_views, strict=True):
        children.append(_child_run_from_view(view, video=video, tenant_id=tenant_id))
        view["source_ordinal"] = int(video.get("source_ordinal") or 0)
        events_by_video[str(video.get("id") or "")] = list(view.get("events") or [])
        # 055 T028：显式七项指纹 + CacheLookup 命中声明（执行器已带则验证透传）。
        audit = _cache_reuse_audit(
            video, view,
            content_hash=media_hashes.get(str(video.get("id") or ""), ""),
            model_profile_id=model_profile_id)
        view["cache_reuse"] = audit
        cache_audits[str(video.get("id") or "")] = audit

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

    # 055 T026：合并输出的子行补调度审计字段（起止时刻/排队位置/实测墙钟）。
    schedule_by_id = {str(row.get("video_id") or ""): row for row in scheduling["queue"]}
    for row in merged.get("children") or []:
        sched = schedule_by_id.get(str(row.get("video_id") or ""))
        if sched:
            for key in ("started_at", "finished_at", "queue_position",
                        "queue_wait_s", "child_wall_s"):
                row.setdefault(key, sched.get(key))
    # 稳定段号回填：合并/覆盖行按 video_id 排序，但都带上附件顺序段号，
    # 消费方（dossier/前端）可据此稳定呈现"第 N 段"，不随执行顺序漂移。
    ordinal_by_id = {str(v.get("id") or ""): int(v.get("source_ordinal") or 0) for v in videos}
    for row in merged.get("children") or []:
        row["source_ordinal"] = ordinal_by_id.get(str(row.get("video_id") or ""), 0)
    for row in (merged.get("coverage") or {}).get("videos") or []:
        row["source_ordinal"] = ordinal_by_id.get(str(row.get("video_id") or ""), 0)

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
    if duplicate_media:
        limitations.extend(duplicate_media["declarations_zh"])
    for child in failed_children:
        limitations.append(
            f"子勘查 {child.video_id} 失败（{child.error_zh or '未给原因'}）；"
            "其未看时段计入失败覆盖，不抵消其它子勘查。")
    if skipped_specs:
        limitations.append(
            f"另有 {len(skipped_specs)} 段视频因并发/预算上限未提交，已计入未看覆盖。")
    if real_executor_wired:
        limitations.append(
            "A4 迁移状态：每个子勘查都由同一条 Video Agent Loop 真实执行"
            "（覆盖图 + 工具轨迹 + 未看区间），父级只做三态合并与 dossier 输出。")
    else:
        limitations.append(
            "A4 迁移状态：外层 for-each 与三态合并已完成；本轮没有真实子执行器，"
            "只读既有产物或注入了非生产执行器，保留口径不一致标注。")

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
    dossier["migration"] = migration_block(
        executor=executor, submitted=len(submitted), skipped=len(skipped_specs),
        real_executor_wired=real_executor_wired)
    dossier["execution_mode"] = (
        "for_each_video_agent_loop" if real_executor_wired else "for_each_dossier_view")
    if duplicate_media:
        dossier["media_duplicates"] = duplicate_media
    dossier["media_hashes"] = {k: v for k, v in media_hashes.items() if v}
    # T103/FR-076：标注跟着产物走；真实循环已接时换成统一口径，回退时保留不一致标注。
    dossier.update(consistency)
    dossier["videos"] = [{
        "video_id": v.get("id"), "name": v.get("name"),
        "source_ordinal": v.get("source_ordinal"),
        "duration_s": v.get("duration_s"), "camera_id": v.get("camera_id") or "",
        "site_id": v.get("site_id") or "", "capture_time": v.get("capture_time") or "",
        "submitted": str(v.get("id")) in {str(item.get("id")) for item in submitted},
    } for v in videos]

    # 055 T026/T027：并行调度审计 + 每源分桶投影 + 实测墙钟对账（投影≠实测）。
    dossier["scheduling"] = scheduling
    dossier["unsubmitted_sources"] = list(skipped_specs)
    dossier["region_effort_projection"] = region_projection
    dossier["cache_reuse_audits"] = cache_audits
    cost_account = _region_cost_account(
        child_views, parent_wall_s=parent_wall_s, parent_cpu_s=parent_cpu_s,
        merge_cost=merge_cost, review_cost=review_cost)
    dossier["region_cost_account"] = cost_account

    # 055 A4 案卷自动融合（多视频时）：确定性两轨归约 + V35 落库 + 区域案卷。
    # 加法字段 region_dossier；失败诚实声明，不伪造融合计数。零模型调用。
    region_block: dict | None = None
    if len(submitted) >= 2:
        try:
            region_block = _region_fusion_block(
                db, tenant_id=tenant_id, user_id=user_id,
                submitted=submitted, skipped_specs=skipped_specs,
                children=children, child_views=child_views, tasks=tasks,
                media_hashes=media_hashes, investigation_id=investigation_id,
                lang=lang, cost_account=cost_account)
        except Exception as exc:  # noqa: BLE001 - 融合失败不拖垮案卷；如实降级
            region_error = f"{type(exc).__name__}: {exc}"[:300]
            dossier["region_fusion_error"] = {
                "reason": region_error,
                "declaration_zh": f"区域融合失败（{region_error}）：未产出区域案卷，不伪造融合计数。",
                "declaration_en": (f"Region fusion failed ({region_error}): no region dossier was "
                                   "produced; fusion counts are not fabricated."),
            }
            limitations.append(f"区域融合失败（{region_error}）：未产出区域案卷，不伪造融合计数。")
    if region_block is not None:
        dossier["region_dossier"] = region_block["region_dossier"]
        dossier["region_fusion"] = region_block["region_fusion"]
        dossier["region_timeline"] = region_block["region_timeline"]

    status = "ok"
    reason = ""
    if not submitted or all(child.status == "failed" for child in children):
        status = "degraded"
        reason = "all_children_failed"
    result = {
        "status": status,
        **({"reason": reason} if reason else {}),
        "dossier": dossier,
        "timeline": timeline,
        "children": merged.get("children") or [child.to_dict() for child in children],
        "child_views": child_views,
        "merge": merged,
        "migration": dossier["migration"],
        "execution_mode": (
            "for_each_video_agent_loop" if real_executor_wired else "for_each_dossier_view"),
        "scheduling": scheduling,
        "region_effort_projection": region_projection,
        "region_cost_account": cost_account,
        **consistency,
    }
    if region_block is not None:
        result["region_dossier"] = region_block["region_dossier"]
        result["region_fusion"] = region_block["region_fusion"]
    return result
