"""继承投影与区间失效（033 P3 · T056/T057 · FR-053..058）。

**两件事，一条底线**：

1. `project_inherited()`：接续上一轮账本时，只把**可复用产物**投影成本轮起点——
   覆盖、观察、结论、被否证假设、待回看标记、未看区间、指纹。**不继承推理链
   （steps）与预算用量（budget/used），也不继承成本账本、足迹与作业状态**：
   旧账花掉的钱不能让新 run 一开局就"余额耗尽"（宪法 V 的降级要如实、不能自伤），
   旧推理链也不该冒充本轮决策过程。
2. `interval_invalidation()`：指纹变化时做**区间级**判定，而不是"有失效项整份丢弃"。
   内容哈希变化 → 全部作废；索引/判据/工具变化 → 受影响区间失效（索引类退回未看）；
   时间基准变化 → 重算时间指针、结论降级为疑似；模型/提示词变化 → **不降级**，
   只标"旧档位 / 旧表述"。判定口径复用 `fingerprint.compare()`，本模块不另立一套。

底线：**没校验过的旧账不得当既成事实**。`project_inherited()` 的前置条件是
调用方已用 `fingerprint.compare()` 确认可继承；`resume_projection()` 把这套
"读账本 → 比指纹 → 投影/拒绝"组合成一个入口，拒绝时给双语原因。

清单映射（FR-058 的 L2 继承清单 → 现有账本字段）：

| FR-058 要求 | 现有落点 | 本模块处理 |
|---|---|---|
| 已看窗口 | `coverage` 五分区 | 整块继承 + meta 摘要 |
| 已确认结论 | `findings` | 整条继承 |
| 被否证假设 | `falsified` | 整条继承（别重推一遍） |
| 待回看标记 | `coverage.failed` + `open_questions` | 账本没有独立 revisit 字段，**不编第三种标记** |
| 未覆盖区间 | `coverage.unknown` | meta 里单列（状态里已在 coverage 内） |
| 指纹 | `state.raw["fingerprint"]` | 继承（T097 落点） |
| 时间线 / 台账 | T044/T045 独立模块 | 本版**未投影**，在 meta.dropped 明写 |
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import coverage as coverage_mod
from . import fingerprint as fingerprint_mod
from . import store as investigation_store
from .state import InvestigationState

#: 投影清单（顺序即 `meta.inherited` 的顺序）。`revisit`/`unwatched` 是从
#: `coverage` 派生的声明项，不另存一份，避免两份真相。
INHERITED_FIELDS = (
    "coverage",
    "observations",
    "findings",
    "falsified",
    "open_questions",
    "revisit",
    "unwatched",
    "budget_balance",
    "fingerprint",
)

#: 明确不继承的字段：`(field, reason_code, reason_zh, reason_en)`。
NOT_INHERITED: tuple[tuple[str, str, str, str], ...] = (
    ("steps", "reasoning_chain",
     "推理链只属于上一轮决策过程，新 run 从空轨迹开始。",
     "the reasoning chain belongs to the previous round; the new run starts with empty steps"),
    ("budget", "budget_usage_not_inherited",
     "预算用量不继承（新 run 重新起账）；只投影余额，见 project_budget() / meta.budget。",
     "budget usage is not inherited (the new run starts a fresh ledger); only the balance is "
     "projected, see project_budget() / meta.budget"),
    ("cost_entries", "old_cost_not_recharged",
     "旧轮成本账不并入新账，否则本轮成本报表会把两轮算在一起。",
     "previous cost entries are not re-booked into the new ledger, or the report would merge rounds"),
    ("visited", "footprint_per_run",
     "足迹是每轮的执行审计，不跨轮复用；证据指针仍由继承的观测承载。",
     "footprints are per-run execution audit and are not reused across rounds; evidence pointers "
     "still travel with the inherited observations"),
    ("status", "new_run_status",
     "上一轮状态（answered/failed 等）不继承，新 run 从 created 开始。",
     "the previous status (answered/failed, ...) is not inherited; the new run starts at created"),
    ("entities", "timeline_not_projected",
     "实体时间线/台账未在本版投影（T044/T045 是独立模块）。",
     "entity timeline/ledger is not projected in this version (T044/T045 are standalone modules)"),
    ("free_signal_passed", "free_signal_per_run",
     "免费信号留痕按轮重建（宪法 II：L0 必须先于模型调用）。",
     "the free-signal trace is rebuilt per run (Principle II: L0 precedes any model call)"),
    ("free_signal_detail", "free_signal_per_run",
     "免费信号的明细（首个原语/覆盖率）属于上一轮，不冒充本轮留痕。",
     "the free-signal detail (first op/coverage) belongs to the previous round and must not "
     "masquerade as this round's trace"),
    ("role", "role_per_run",
     "角色按本轮新建（默认 investigator），旧角色不继承。",
     "the role is created fresh for this run (investigator by default); the old role is not inherited"),
)

#: 指纹项 → 双语标签（区间失效声明用）。
ITEM_LABELS: dict[str, tuple[str, str]] = {
    "content": ("内容哈希", "content hash"),
    "timebase": ("时间基准", "time base"),
    "index": ("索引版本", "index version"),
    "criteria": ("判据版本", "criteria version"),
    "tools": ("工具版本", "tools version"),
    "model": ("模型档位", "model tier"),
    "prompt": ("提示词版本", "prompt version"),
}

#: `spans` 里允许透传的标注字段（其余 payload 丢弃，避免把任意结构带进声明）。
_SPAN_ANNOTATIONS = ("span_id", "lane", "op", "reason_code")

_EPS = 1e-6


# ---------------------------------------------------------------------------
# 继承投影
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Projection:
    """一次继承投影：新状态 + 声明用 meta。

    `for state, meta in projection` 也可以拆包（保持调用方习惯）。
    """

    state: InvestigationState
    meta: dict[str, Any]

    def __iter__(self):
        yield self.state
        yield self.meta

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state.to_dict(), "meta": self.meta}


def _as_state(prev: InvestigationState | Mapping[str, Any]) -> InvestigationState:
    if isinstance(prev, InvestigationState):
        return prev
    if isinstance(prev, Mapping):
        return InvestigationState.from_dict(dict(prev))
    raise ValueError("prev 必须是 InvestigationState 或它的 dict / prev must be a state or its dict")


def _text_field(raw: Mapping[str, Any], *path: str, default: Any = "") -> Any:
    cursor: Any = raw
    for key in path:
        if not isinstance(cursor, Mapping):
            return default
        cursor = cursor.get(key)
    return default if cursor is None else cursor


def _seconds(entries: Any) -> float:
    total = 0.0
    for item in entries or ():
        try:
            total += max(0.0, float(item.get("t_end") or 0.0) - float(item.get("t_start") or 0.0))
        except (TypeError, ValueError):
            continue
    return round(total, 6)


def _spans_of(entries: Any, *, keep_reason: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in entries or ():
        if not isinstance(item, Mapping):
            continue
        try:
            t0 = float(item.get("t_start") or 0.0)
            t1 = float(item.get("t_end") or 0.0)
        except (TypeError, ValueError):
            continue
        if t1 - t0 <= _EPS:
            continue
        span: dict[str, Any] = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
        if keep_reason:
            span["reason_code"] = str(item.get("reason_code") or "unavailable")
        out.append(span)
    return out


def _coverage_summary(cov: Mapping[str, Any]) -> dict[str, Any]:
    partition = coverage_mod.partition(dict(cov))
    return {
        "duration_s": round(float(cov.get("duration_s") or 0.0), 6),
        "accounted_s": round(float(cov.get("accounted_s") or 0.0), 6),
        "ratio": coverage_mod.ratio(dict(cov)),
        "seconds": {key: round(value, 6) for key, value in partition.items()},
        "gaps": coverage_mod.gaps(dict(cov)),
    }


def _dropped_entries(prev: InvestigationState) -> list[dict[str, Any]]:
    raw = prev.raw
    out: list[dict[str, Any]] = []
    for field, code, reason_zh, reason_en in NOT_INHERITED:
        value = raw.get(field)
        if value is None:
            continue
        count = len(value) if isinstance(value, (list, tuple)) else None
        out.append({
            "field": field,
            "reason_code": code,
            "count": count,
            "reason_zh": reason_zh,
            "reason_en": reason_en,
        })
    return out


#: 预算四轴（与 `state.empty_budget` / `investigation-state@1` 一致）。
BUDGET_AXES = ("tokens", "wall_s", "cpu_s", "frames")

#: 预算轴 → 双语标签（投影声明用）。
BUDGET_AXIS_LABELS: dict[str, tuple[str, str]] = {
    "tokens": ("tokens", "tokens"),
    "wall_s": ("墙钟秒", "wall seconds"),
    "cpu_s": ("CPU 秒", "CPU seconds"),
    "frames": ("帧数", "frames"),
}

#: 预算预设（与 schema enum 一致）。
BUDGET_PRESETS = ("fast", "standard", "thorough", "unlimited")


def project_budget(prev: InvestigationState | Mapping[str, Any], settings: Any) -> dict[str, Any]:
    """只投影**余额**（`total - used`），不继承用量、扩展记录与停止状态（T058 / FR-058）。

    口径（写进声明，便于审计）：

    - `preset` 沿用上一轮；各轴总量按该 preset 从 `settings` **重新计算**（不复制旧数字，
      避免 settings 改了以后仍按旧上限跑）。
    - 上一轮跟踪过的轴（`total > 0`）：`余额 = max(0, total - used)`；新 run 的
      `total` 就是这个余额、`used = 0`——**只带余额**，所以第 2/3 轮不会重置回满额。
      若新 preset 的上限比余额更小，则取二者较小值（政策收紧不被旧余额绕过）。
    - 上一轮未跟踪的轴（`total <= 0`）：按本轮 preset 给满额（没有旧用量可扣）。
    - 用量归零；`extension_locked` / `expansions` / `acknowledgement` / `stopped_by_budget`
      重置（这些是上一轮的运行状态，不是余额）。余额耗尽的轴会重新置
      `stopped_by_budget=True` 并声明"已用尽"，**不得**把 0 余额当成"不限额度"。

    返回 `{preset, budget, dims, preset_total, exhausted, declarations_zh/en, summary_zh/en}`；
    `budget` 是可直接放进 `InvestigationState` 的 schema 形状字典。
    """
    prev = _as_state(prev)
    prev_budget = dict(prev.raw.get("budget") or {})
    preset = str(prev_budget.get("preset") or "standard")
    if preset not in BUDGET_PRESETS:
        preset = "standard"
    from .service import budget_dims  # 局部导入：避免 loop 包内循环

    fresh = budget_dims(settings, preset)
    threshold = float(getattr(settings, "investigation_budget_warn_ratio", 0.8))
    threshold = min(1.0, max(0.0, threshold))

    dims: dict[str, dict[str, float]] = {}
    details: dict[str, dict[str, Any]] = {}
    exhausted_axes: list[str] = []
    inherited_axes: list[str] = []
    fresh_axes: list[str] = []
    for axis in BUDGET_AXES:
        source = dict((prev_budget.get("dims") or {}).get(axis) or {})
        previous_total = max(0.0, float(source.get("total") or 0.0))
        previous_used = max(0.0, float(source.get("used") or 0.0))
        preset_total = round(float((fresh.get(axis) or {}).get("total") or 0.0), 6)
        if previous_total > 0:
            balance = round(max(0.0, previous_total - previous_used), 6)
            inherited_axes.append(axis)
            if preset_total > 0:
                balance = round(min(balance, preset_total), 6)
            if balance <= 0:
                exhausted_axes.append(axis)
            new_total = balance
        else:
            # 上一轮没跟踪该轴：没有余额可继承，按本轮 preset 重算满额。
            fresh_axes.append(axis)
            new_total = preset_total
        dims[axis] = {"total": round(new_total, 6), "used": 0.0}
        details[axis] = {
            "total": round(new_total, 6),
            "used": 0.0,
            "balance": None if previous_total <= 0 else round(new_total, 6),
            "previous_total": round(previous_total, 6),
            "previous_used": round(previous_used, 6),
            "preset_total": preset_total,
            "tracked_previous": previous_total > 0,
        }

    budget = {
        "preset": preset,
        "dims": dims,
        "used_ratio": 0.0,
        "threshold": round(threshold, 6),
        "extension_locked": False,
        "expansions": [],
        "acknowledgement": None,
        "stopped_by_budget": bool(exhausted_axes),
    }
    if inherited_axes:
        shown_zh = "、".join(
            f"{BUDGET_AXIS_LABELS[axis][0]} {details[axis]['previous_total']:g}"
            f"−{details[axis]['previous_used']:g}={details[axis]['total']:g}"
            for axis in inherited_axes)
        shown_en = ", ".join(
            f"{BUDGET_AXIS_LABELS[axis][1]} {details[axis]['previous_total']:g}"
            f"-{details[axis]['previous_used']:g}={details[axis]['total']:g}"
            for axis in inherited_axes)
    else:
        shown_zh = shown_en = ""
    declarations_zh = []
    declarations_en = []
    if inherited_axes:
        declarations_zh.append(
            f"预算只继承余额（{shown_zh}），用量归零；按 preset={preset} 重算上限，"
            "不继承推理链与上一轮停止状态。")
        declarations_en.append(
            f"only budget balance is inherited ({shown_en}), usage resets to zero; caps are "
            f"recomputed for preset={preset}; reasoning chain and previous stop state are not inherited.")
    if fresh_axes:
        labels_zh = "、".join(BUDGET_AXIS_LABELS[axis][0] for axis in fresh_axes)
        labels_en = ", ".join(BUDGET_AXIS_LABELS[axis][1] for axis in fresh_axes)
        declarations_zh.append(f"上一轮未跟踪 {labels_zh}，本轮按 preset 重算满额。")
        declarations_en.append(f"{labels_en} were untracked last round; this round starts at the "
                               f"recomputed preset caps.")
    if exhausted_axes:
        labels_zh = "、".join(BUDGET_AXIS_LABELS[axis][0] for axis in exhausted_axes)
        labels_en = ", ".join(BUDGET_AXIS_LABELS[axis][1] for axis in exhausted_axes)
        declarations_zh.append(f"{labels_zh} 上一轮已用尽（余额 0）：本轮按已耗尽处理，"
                               "不得当成不限额度，需先申请扩张。")
        declarations_en.append(f"{labels_en} were exhausted last round (zero balance); this round "
                               "must be treated as exhausted, not unlimited, until an extension is granted.")
    summary_zh = "预算投影：" + ("".join(declarations_zh) if declarations_zh
                                 else "上一轮没有可用预算口径，本轮按 preset 重算满额。")
    summary_en = "budget projection: " + (" ".join(declarations_en) if declarations_en
                                          else "no usable previous budget; this round starts at "
                                               "the recomputed preset caps.")
    return {
        "preset": preset,
        "budget": budget,
        "dims": details,
        "preset_total": {axis: round(float((fresh.get(axis) or {}).get("total") or 0.0), 6)
                         for axis in BUDGET_AXES},
        "exhausted": bool(exhausted_axes),
        "exhausted_axes": exhausted_axes,
        "inherited_axes": inherited_axes,
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
        "summary_zh": summary_zh,
        "summary_en": summary_en,
    }


def project_inherited(prev: InvestigationState | Mapping[str, Any], *,
                      question: str, lang: str, video: Mapping[str, Any] | None,
                      settings: Any, conversation_id: str) -> Projection:
    """把上一轮账本投影成本轮起点（FR-053/058）。

    **前置条件**：调用方已确认 `fingerprint.compare(prev.fingerprint, current)` 允许接续。
    本函数不做判定、也不"顺手把旧指纹洗成新指纹"——新状态里保留上一轮指纹
    （T097 落点），下一轮再比时能继续发现变化。

    `video` 缺省时从上一轮的 `scope` 反推时长/帧率（同视频同会话接续）；给了就
    必须与上一轮一致，否则抛 `ValueError`（时基不一致不能静默投影，先做指纹判定）。
    """
    prev = _as_state(prev)
    prev_scope = dict(prev.raw.get("scope") or {})
    time_base = dict(prev_scope.get("time_base") or {})
    prev_duration = float(prev_scope.get("t_end")
                          or time_base.get("duration_s") or 0.0)
    prev_fps = float(time_base.get("fps_measured") or 0.0)
    prev_video_id = str(prev_scope.get("video_id") or "")

    video = dict(video or {})
    video_id = str(video.get("id") or prev_video_id)
    if video_id and prev_video_id and video_id != prev_video_id:
        raise ValueError("video_id_mismatch：同视频同会话才能接续 / "
                         "video_id_mismatch: continuation requires the same video")
    duration = video.get("duration_s")
    duration = prev_duration if duration in (None, "") else float(duration)
    if abs(float(duration) - prev_duration) > 1e-3:
        raise ValueError(
            "duration_mismatch：视频时长与上一轮不同，先做时间基准/指纹判定再投影 / "
            "duration_mismatch: duration differs from the previous round; verify the "
            "time base/fingerprint before projecting")
    fps = video.get("fps")
    fps = prev_fps if fps in (None, "") else float(fps)

    # T058：只投影余额，不继承用量/扩展/停止状态；preset 总量按 settings 重算。
    budget_projection = project_budget(prev, settings)
    preset = str(budget_projection["preset"])
    state = InvestigationState.new(
        question=str(question or "").strip() or str(_text_field(prev.raw, "question", "text")),
        lang="en" if str(lang or "").lower().startswith("en") else "zh",
        video_id=video_id,
        duration_s=float(duration),
        fps_measured=float(fps or 0.0),
        preset=preset,
        budget_dims={axis: {"total": budget_projection["preset_total"][axis], "used": 0.0}
                     for axis in BUDGET_AXES},
        threshold=float(budget_projection["budget"]["threshold"]),
    )

    inherited_coverage = dict(prev.raw.get("coverage") or {})
    inherited_open_questions = copy.deepcopy(prev.raw.get("open_questions") or [])
    patch: dict[str, Any] = {
        "scope": {
            **dict(state.raw.get("scope") or {}),
            "conversation_id": str(conversation_id or ""),
            # 同一视频同会话继续用上一轮的媒体/目录版本口径；指纹判定仍会挡变化。
            "media_version": str(prev_scope.get("media_version")
                                 or dict(state.raw.get("scope") or {}).get("media_version") or "v1"),
            "catalog_version": prev_scope.get("catalog_version"),
        },
        "fingerprint": copy.deepcopy(prev.raw.get("fingerprint")),
        "inherited_from": prev.investigation_id,
        "coverage": copy.deepcopy(inherited_coverage),
        "observations": copy.deepcopy(prev.raw.get("observations") or []),
        "findings": copy.deepcopy(prev.raw.get("findings") or []),
        "falsified": copy.deepcopy(prev.raw.get("falsified") or []),
        "open_questions": inherited_open_questions,
        "budget": copy.deepcopy(budget_projection["budget"]),
    }
    state = state.evolve(**patch)

    pending_questions = [item for item in inherited_open_questions
                         if str(item.get("status") or "open") == "open"]
    revisit = {
        "failed_spans": _spans_of(inherited_coverage.get("failed"), keep_reason=True),
        "open_questions": pending_questions,
        "note_zh": ("账本没有独立的‘待回看’字段：这里用 failed 区段（工具失败/超时，需重试）"
                    "与未回答子问题作为待回看标记，不编造额外标记。"),
        "note_en": ("The ledger has no dedicated revisit field: failed spans (tool failure/timeout, "
                    "to retry) and unanswered sub-questions are used as revisit markers; no "
                    "invented markers."),
    }
    unwatched_spans = _spans_of(inherited_coverage.get("unknown"))
    unwatched = {
        "spans": unwatched_spans,
        "total_s": _seconds(unwatched_spans),
        "note_zh": "这些区间上一轮没看，接续后仍需补看；不得当作已看。",
        "note_en": "these spans were not watched in the previous round; they remain unwatched "
                   "and must not be treated as seen",
    }

    inherited = [
        {"field": "coverage", "count": len(coverage_mod.gaps(dict(inherited_coverage))),
         "detail": _coverage_summary(inherited_coverage)},
        {"field": "observations", "count": len(state.raw.get("observations") or [])},
        {"field": "findings", "count": len(state.raw.get("findings") or [])},
        {"field": "falsified", "count": len(state.raw.get("falsified") or [])},
        {"field": "open_questions", "count": len(inherited_open_questions)},
        {"field": "revisit", "count": len(revisit["failed_spans"]) + len(revisit["open_questions"]),
         "detail": {"failed_spans": len(revisit["failed_spans"]),
                    "open_questions": len(revisit["open_questions"])}},
        {"field": "unwatched", "count": len(unwatched_spans),
         "detail": {"total_s": unwatched["total_s"]}},
        {"field": "budget_balance", "count": len(budget_projection["inherited_axes"]),
         "detail": budget_projection["dims"]},
        {"field": "fingerprint", "present": bool(prev.raw.get("fingerprint")),
         "detail": copy.deepcopy(prev.raw.get("fingerprint"))},
    ]
    fallback_question = not str(question or "").strip()
    meta: dict[str, Any] = {
        "status": "projected",
        "prev_investigation_id": prev.investigation_id,
        "new_investigation_id": state.investigation_id,
        "conversation_id": str(conversation_id or ""),
        "question": {
            "text": str(state.raw.get("question", {}).get("text") or ""),
            "lang": str(state.raw.get("question", {}).get("lang") or "zh"),
            "fallback_used": fallback_question,
        },
        "video": {"video_id": video_id, "duration_s": round(float(duration), 6),
                  "fps": round(float(fps or 0.0), 6)},
        "preset": preset,
        "inherited": inherited,
        "dropped": _dropped_entries(prev),
        "revisit": revisit,
        "unwatched": unwatched,
        "budget": budget_projection,
        "fingerprint": copy.deepcopy(prev.raw.get("fingerprint")),
        "preconditions_zh": "调用方必须先通过 fingerprint.compare()；本函数不代替指纹判定，"
                            "也不把旧指纹洗成新指纹。",
        "preconditions_en": "the caller must pass fingerprint.compare() first; this function "
                            "neither judges fingerprints nor rewrites the old fingerprint",
        "limits_zh": ["本函数默认全量继承覆盖/观测/结论/被否证假设/待办问题（清单见 inherited）；"
                      "需要容量上限时用 loop/compress.py（T060）压缩，并由它输出压缩声明。"],
        "limits_en": ["this function inherits coverage/observations/findings/falsified/open "
                      "questions in full (see inherited); for capacity limits use "
                      "loop/compress.py (T060), which emits the compression declaration."],
    }
    meta["summary_zh"] = (
        f"继承上一轮 {prev.investigation_id}：覆盖 "
        f"{_coverage_summary(inherited_coverage)['ratio'] * 100:.0f}%，"
        f"观测 {len(state.raw.get('observations') or [])} 条、"
        f"结论 {len(state.raw.get('findings') or [])} 条、"
        f"被否证假设 {len(state.raw.get('falsified') or [])} 条、"
        f"待回看 {len(revisit['failed_spans']) + len(inherited_open_questions)} 项、"
        f"未看 {len(unwatched_spans)} 段；{budget_projection['summary_zh']}"
        "不继承推理链、预算用量、成本账与足迹。")
    meta["summary_en"] = (
        f"inherited from {prev.investigation_id}: coverage "
        f"{_coverage_summary(inherited_coverage)['ratio'] * 100:.0f}%, "
        f"{len(state.raw.get('observations') or [])} observation(s), "
        f"{len(state.raw.get('findings') or [])} finding(s), "
        f"{len(state.raw.get('falsified') or [])} falsified hypothesis(es), "
        f"{len(revisit['failed_spans']) + len(inherited_open_questions)} revisit item(s), "
        f"{len(unwatched_spans)} unwatched span(s); {budget_projection['summary_en']} "
        f"reasoning chain, budget usage, cost ledger and footprints are not inherited.")
    return Projection(state=state, meta=meta)


# ---------------------------------------------------------------------------
# 区间级失效
# ---------------------------------------------------------------------------


def _normalize_spans(spans: Iterable[Any] | None) -> list[dict[str, Any]]:
    """把 `(t0,t1)` / `{"t_start","t_end",...}` 规格化成区间列表。"""
    if spans is None:
        return []
    if isinstance(spans, Mapping):
        raise ValueError("spans 必须是区间列表，不是单个对象 / spans must be a list")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(spans):
        if isinstance(item, Mapping):
            t0 = item.get("t_start")
            t1 = item.get("t_end")
            extra = {key: item[key] for key in _SPAN_ANNOTATIONS if key in item}
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes)):
            pair = list(item)
            if len(pair) != 2:
                raise ValueError(f"spans[{index}] 必须是 (t_start,t_end)")
            t0, t1 = pair
            extra = {}
        else:
            raise ValueError(f"spans[{index}] 不是区间 / not a span")
        try:
            start, end = float(t0), float(t1)
        except (TypeError, ValueError):
            raise ValueError(f"spans[{index}] 的时间不是数字 / non-numeric span") from None
        if not math.isfinite(start) or not math.isfinite(end):
            raise ValueError(f"spans[{index}] 的时间不是有限数字 / non-finite span time")
        if end < start:
            raise ValueError(f"spans[{index}] 的 t_end < t_start")
        span = {"t_start": round(start, 6), "t_end": round(end, 6), **extra}
        out.append(span)
    return out


def _item_phrase(items: Sequence[str], *, zh: bool) -> str:
    labels = [ITEM_LABELS.get(item, (item, item))[0 if zh else 1] for item in items]
    if not labels:
        return ""
    return "、".join(labels) if zh else ", ".join(labels)


def _reason_for(items: Sequence[str], *, action: str, zh: bool) -> str:
    phrase = _item_phrase(items, zh=zh)
    if not phrase:
        return ""
    if "content" in items and action == "invalidate":
        return (f"因视频{phrase}变化，旧结论全部作废，必须重建账本" if zh
                else f"the video {phrase} changed; all conclusions are void and the ledger must be rebuilt")
    if action == "reset_to_unwatched":
        return (f"因{phrase}变化，受影响区间退回未看，需重新取证" if zh
                else f"{phrase} changed; affected spans fall back to unwatched and must be re-examined")
    if action == "degrade":
        return (f"因{phrase}变化，时间指针需重算，相关结论降级为疑似" if zh
                else f"{phrase} changed; time pointers must be recomputed and conclusions are "
                     f"downgraded to suspected")
    if action == "label_only":
        return (f"因{phrase}变化，结论保留但标记旧档位/旧表述，复核后才能升回" if zh
                else f"{phrase} changed; conclusions are kept but labelled as old tier/wording "
                     f"until re-reviewed")
    return (f"因{phrase}变化，受影响区间失效，需重看" if zh
            else f"{phrase} changed; affected spans are invalidated and must be re-examined")


def _span_entry(span: Mapping[str, Any], *, action: str,
                items: Sequence[str]) -> dict[str, Any]:
    entry = dict(span)
    entry["action"] = action
    entry["reason_codes"] = list(items)
    entry["reason_zh"] = _reason_for(items, action=action, zh=True)
    entry["reason_en"] = _reason_for(items, action=action, zh=False)
    return entry


def interval_invalidation(prev_fp: Mapping[str, Any] | None,
                          cur_fp: Mapping[str, Any] | None, *,
                          spans: Iterable[Any] | None) -> dict[str, Any]:
    """按七项指纹差异给出**区间级**失效/降级/可复用清单（FR-055/056）。

    `spans` 传的是"受本次变化影响的区间"（由调用方按能力筛选：索引/判据/工具
    各自影响的区间）；本函数不做语义归类，因此**未传入的区间不会被判定**，
    声明里会写明这一点，避免"没列出来 = 没问题"的误读。

    返回四类区间 + 双语声明：

    - `invalid`：必须重看；索引类变化的动作为 `reset_to_unwatched`（退回未看）；
    - `degraded`：时间基准变化 / 内容哈希缺失 → 结论降级为疑似（指针可重算后复用）；
    - `labelled`：模型/提示词变化 → **不降级**，只标"旧档位/旧表述"（`reusable=true`）；
    - `reusable`：指纹未变，原样可复用。
    """
    cmp = fingerprint_mod.compare(
        dict(prev_fp) if isinstance(prev_fp, Mapping) else None,
        dict(cur_fp) if isinstance(cur_fp, Mapping) else {},
    )
    normalized = _normalize_spans(spans)
    invalidated = list(cmp.get("invalidated") or [])
    degraded_items = list(cmp.get("degraded") or [])
    hard_invalidated = [item for item in invalidated if item != "timebase"]
    content_unknown = "content" in degraded_items

    invalid: list[dict[str, Any]] = []
    degraded: list[dict[str, Any]] = []
    labelled: list[dict[str, Any]] = []
    reusable: list[dict[str, Any]] = []
    declarations_zh: list[str] = []
    declarations_en: list[str] = []
    verdict = "match"

    def _invalid(items: Sequence[str], *, action: str) -> None:
        for span in normalized:
            invalid.append(_span_entry(span, action=action, items=items))

    if cmp["reason_code"] == "no_fingerprint":
        verdict = "no_fingerprint"
        items = ["content"]
        for span in normalized:
            invalid.append(_span_entry(span, action="invalidate", items=items))
            invalid[-1]["reason_zh"] = "上一轮账本没有指纹，无法校验同一素材/同一判据，按新勘查处理"
            invalid[-1]["reason_en"] = ("the previous ledger has no fingerprint; sameness cannot be "
                                        "verified, so this is treated as a new run")
        declarations_zh.append("上一轮账本没有指纹，无法校验是否同一素材；所有传入区间按新勘查处理。")
        declarations_en.append("The previous ledger has no fingerprint; sameness cannot be verified, "
                               "so every provided span is treated as a new run.")
    elif cmp["reason_code"] == "content_changed" or "content" in hard_invalidated:
        verdict = "rebuild_ledger"
        _invalid(["content"], action="invalidate")
        declarations_zh.append("因视频内容哈希变化，全部结论作废，账本重建；传入区间无一可复用。")
        declarations_en.append("The video content hash changed: all conclusions are void and the "
                               "ledger is rebuilt; none of the provided spans is reusable.")
    elif hard_invalidated:
        action = "reset_to_unwatched" if "index" in hard_invalidated else "invalidate"
        verdict = "reset_to_unwatched" if action == "reset_to_unwatched" else "invalidate_spans"
        _invalid(hard_invalidated, action=action)
        declarations_zh.append(_reason_for(hard_invalidated, action=action, zh=True)
                               + f"（{len(normalized)} 段）。")
        declarations_en.append(_reason_for(hard_invalidated, action=action, zh=False)
                               + f" ({len(normalized)} span(s)).")
        if degraded_items:
            declarations_zh.append("此外模型/提示词也变化：本次已按失效处理，复核时仍需标注旧档位/旧表述。")
            declarations_en.append("Model/prompt also changed: spans are invalidated anyway, but "
                                   "review should still mark the old tier/wording.")
    elif "timebase" in invalidated:
        verdict = "degrade_timebase"
        for span in normalized:
            degraded.append(_span_entry(span, action="degrade", items=["timebase"]))
        declarations_zh.append("因时间基准变化，时间指针需重算；传入区间保留但结论降级为疑似。")
        declarations_en.append("The time base changed: time pointers must be recomputed; provided "
                               "spans are kept but conclusions are downgraded to suspected.")
        if degraded_items:
            declarations_zh.append("此外模型/提示词也变化：保留时仍需标注旧档位/旧表述。")
            declarations_en.append("Model/prompt also changed: label the old tier/wording when keeping them.")
    elif not cmp["ok"]:
        # 防御：fingerprint.compare 判不可继承、却没给 invalidated 明细（未来新增项）
        # 时，宁可整份失效，也不许落进"可复用"。
        verdict = "invalidate_spans"
        fallback_items = invalidated or ["content"]
        _invalid(fallback_items, action="invalidate")
        declarations_zh.append(
            f"账本指纹不可继承（{cmp['reason_code']}），传入区间按失效处理。")
        declarations_en.append(
            f"the ledger fingerprint is not inheritable ({cmp['reason_code']}); "
            f"provided spans are invalidated.")
    elif content_unknown:
        verdict = "degraded_unverified"
        for span in normalized:
            degraded.append(_span_entry(span, action="degrade", items=["content"]))
        declarations_zh.append("视频内容哈希缺失，未能证明同一素材；传入区间结论降级为疑似，需复核。")
        declarations_en.append("The video content hash is missing, so sameness is unproven; "
                               "conclusions for provided spans are downgraded to suspected.")
    elif degraded_items:
        verdict = "labelled"
        for span in normalized:
            entry = _span_entry(span, action="label_only", items=degraded_items)
            entry["label_zh"] = "旧档位/旧表述（复核后才能升回）"
            entry["label_en"] = "old tier/wording (upgrade only after review)"
            entry["reusable"] = True
            labelled.append(entry)
        declarations_zh.append(_reason_for(degraded_items, action="label_only", zh=True)
                               + "；不直接降级。")
        declarations_en.append(_reason_for(degraded_items, action="label_only", zh=False)
                               + "; no downgrade is applied.")
    else:
        for span in normalized:
            reusable.append({
                **dict(span),
                "action": "reuse",
                "reason_zh": "指纹未变，可复用",
                "reason_en": "fingerprint unchanged; reusable",
            })
        declarations_zh.append(f"账本指纹一致，{len(normalized)} 段可复用。")
        declarations_en.append(f"Fingerprints match; {len(normalized)} span(s) are reusable.")

    notes_zh = ["未传入的区间本函数不做判定——不要因为没出现在清单里就当作没问题。"]
    notes_en = ["Spans that were not passed in are not judged here; absence from these lists is "
                "not evidence that they are fine."]
    if not normalized:
        notes_zh.append("本次没有传入区间，四类清单为空。")
        notes_en.append("No spans were provided, so all four lists are empty.")

    return {
        "verdict": verdict,
        "reason_code": cmp["reason_code"],
        "invalidated_items": invalidated,
        "degraded_items": degraded_items,
        "invalid": invalid,
        "degraded": degraded,
        "labelled": labelled,
        "reusable": reusable,
        "spans": {
            "checked": len(normalized),
            "invalid": len(invalid),
            "degraded": len(degraded),
            "labelled": len(labelled),
            "reusable": len(reusable),
        },
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
        "notes_zh": notes_zh,
        "notes_en": notes_en,
        "fingerprint_diff": {
            "prev": dict(prev_fp) if isinstance(prev_fp, Mapping) else prev_fp,
            "cur": dict(cur_fp) if isinstance(cur_fp, Mapping) else cur_fp,
            "compare": cmp,
        },
    }


# ---------------------------------------------------------------------------
# 作业 / CLI 侧接续入口
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResumeResult:
    """`resume_projection()` 的结果：可接续投影，或一条双语拒绝原因。"""

    status: str
    reason_code: str
    reason_zh: str
    reason_en: str
    projection: Projection | None = None
    fingerprint: dict[str, Any] | None = None
    comparison: dict[str, Any] | None = None
    previous: dict[str, Any] | None = None
    declarations_zh: tuple[str, ...] = ()
    declarations_en: tuple[str, ...] = ()

    @property
    def state(self) -> InvestigationState | None:
        return None if self.projection is None else self.projection.state

    @property
    def meta(self) -> dict[str, Any] | None:
        return None if self.projection is None else self.projection.meta


def _refused(code: str, *, zh: str, en: str,
             comparison: dict[str, Any] | None = None,
             previous: dict[str, Any] | None = None,
             fingerprint: dict[str, Any] | None = None) -> ResumeResult:
    return ResumeResult(
        status="refused", reason_code=code, reason_zh=zh, reason_en=en,
        comparison=comparison, previous=previous, fingerprint=fingerprint,
        declarations_zh=(zh,), declarations_en=(en,),
    )


def _previous_info(prev: InvestigationState) -> dict[str, Any]:
    return {
        "investigation_id": prev.investigation_id,
        "state_version": int(prev.raw.get("state_version") or 1),
        "status": prev.status,
        "question_zh": str(_text_field(prev.raw, "question", "text") or ""),
        "has_fingerprint": bool(prev.raw.get("fingerprint")),
    }


def resume_projection(db, *, tenant_id: str, user_id: str, video_id: str,
                      conversation_id: str,
                      current_fingerprint: Mapping[str, Any] | None = None,
                      question: str = "", lang: str = "",
                      video: Mapping[str, Any] | None = None,
                      settings: Any = None) -> ResumeResult:
    """作业/CLI 接续入口：读上一轮账本 → 比七项指纹 → 投影或**明确拒绝**。

    拒绝优先于猜测（FR-053/054）：

    - 没有会话 id：`conversation_missing`（按视频取账本会把别的会话串味）；
    - 该视频+会话没有上一轮：`no_previous_ledger`；
    - 没提供当前指纹：`current_fingerprint_missing`（不能凭空断言"还是同一素材"）；
    - 指纹不允许继承：沿用 `fingerprint.compare()` 的原因码（如 `content_changed`
      / `invalidated:index`），并带双语原因。

    允许继承但存在**降级项**（模型档位/提示词变化、内容哈希缺失）时，状态为
    `inherited_with_labels`，投影里保留旧账但声明旧档位/未校验；绝不静默升格。
    """
    conversation = str(conversation_id or "").strip()
    if not conversation:
        return _refused(
            "conversation_missing",
            zh="没有会话标识，无法证明是同一会话的追问；拒绝接续，按新勘查处理。",
            en="No conversation id, so this cannot be proven to be a follow-up in the same "
               "conversation; continuation refused and treated as a new run.",
        )
    prev = investigation_store.load_latest(
        db, tenant_id=tenant_id, user_id=user_id, video_id=str(video_id or ""),
        conversation_id=conversation)
    if prev is None:
        return _refused(
            "no_previous_ledger",
            zh="该视频 + 会话没有上一轮账本（或不属于当前租户/用户），按新勘查处理。",
            en="No previous ledger exists for this video + conversation (or it belongs to "
               "another tenant/user); treating this as a new run.",
        )
    previous = _previous_info(prev)
    cur_fp = dict(current_fingerprint) if isinstance(current_fingerprint, Mapping) else None
    if not cur_fp:
        return _refused(
            "current_fingerprint_missing",
            zh="没有提供当前七项指纹，无法证明是同一段素材/同一套判据；拒绝继承旧账。",
            en="The current seven-part fingerprint was not provided, so sameness of media and "
               "criteria cannot be proven; inheriting the old ledger is refused.",
            previous=previous,
        )
    cmp = fingerprint_mod.compare(prev.raw.get("fingerprint"), cur_fp)
    if not cmp["ok"]:
        return _refused(
            str(cmp.get("reason_code") or "fingerprint_mismatch"),
            zh=str(cmp.get("reason_zh") or "账本指纹不匹配，拒绝继承。"),
            en=str(cmp.get("reason_en") or "ledger fingerprint mismatch; inheritance refused."),
            comparison=cmp, previous=previous, fingerprint=cur_fp,
        )

    scope = dict(prev.raw.get("scope") or {})
    time_base = dict(scope.get("time_base") or {})
    resolved_video = dict(video or {})
    resolved_video.setdefault("id", str(scope.get("video_id") or video_id or ""))
    resolved_video.setdefault("duration_s", float(scope.get("t_end")
                                                  or time_base.get("duration_s") or 0.0))
    resolved_video.setdefault("fps", float(time_base.get("fps_measured") or 0.0))
    resolved_question = str(question or "").strip() or str(
        _text_field(prev.raw, "question", "text") or "")
    resolved_lang = str(lang or "").strip() or str(
        _text_field(prev.raw, "question", "lang") or "zh")
    try:
        projection = project_inherited(
            prev, question=resolved_question, lang=resolved_lang,
            video=resolved_video, settings=settings,
            conversation_id=conversation)
    except ValueError as exc:
        return _refused(
            "projection_failed",
            zh=f"接续投影失败：{exc}",
            en=f"continuation projection failed: {exc}",
            comparison=cmp, previous=previous, fingerprint=cur_fp,
        )

    status = "inherited" if not cmp.get("degraded") else "inherited_with_labels"
    unfinished_zh = ("" if prev.status == "answered" else
                     f"上一轮状态为 {prev.status}（未收尾），继承的覆盖/结论可能不完整，以 coverage 为准。")
    unfinished_en = ("" if prev.status == "answered" else
                     f"the previous round ended in status {prev.status} (unfinished); inherited "
                     f"coverage/conclusions may be incomplete — trust the coverage block.")
    declarations_zh = tuple(filter(None, [
        str(cmp.get("reason_zh") or ""),
        str(projection.meta.get("summary_zh") or ""),
        unfinished_zh,
        ("模型/提示词或内容校验存在降级项：继承的结论需标注旧档位/未校验，复核后才能升回。"
         if status == "inherited_with_labels" else ""),
    ]))
    declarations_en = tuple(filter(None, [
        str(cmp.get("reason_en") or ""),
        str(projection.meta.get("summary_en") or ""),
        unfinished_en,
        ("degraded fingerprint items exist: inherited conclusions must be labelled as old "
         "tier/unverified until re-reviewed." if status == "inherited_with_labels" else ""),
    ]))
    return ResumeResult(
        status=status,
        reason_code=str(cmp.get("reason_code") or "match"),
        reason_zh=str(cmp.get("reason_zh") or ""),
        reason_en=str(cmp.get("reason_en") or ""),
        projection=projection,
        fingerprint=cur_fp,
        comparison=cmp,
        previous=previous,
        declarations_zh=declarations_zh,
        declarations_en=declarations_en,
    )


def resume_working_set(
    db_or_store: Any,
    *,
    investigation_id: str,
    tenant_id: str | None = None,
    user_id: str | None = None,
    current_fingerprints: Mapping[str, Any] | Any = None,
    session_slots: Any = None,
    withdrawn_refs: Iterable[Any] = (),
    as_of: Any = None,
    migration: Any = None,
    task_contract: Any = None,
    trace_cursor: Any = None,
    investigation_state: InvestigationState | Mapping[str, Any] | None = None,
    react_coverage: Any = None,
    legacy_run_events: Iterable[Mapping[str, Any]] = (),
    legacy_claims: Iterable[Mapping[str, Any]] = (),
    legacy_deliveries: Iterable[Mapping[str, Any]] = (),
    negative_memories: Iterable[Any] = (),
    claims: Iterable[Mapping[str, Any]] = (),
    negative_memory_review: Iterable[Mapping[str, Any]] = (),
    coverage_sources: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
) -> Any:
    """Restore/revalidate a complete WorkingSet through T013 + T021 (043 T093).

    ``db_or_store`` may be an owner-scoped ``InvestigationSessionStore`` or a
    ``Database`` plus ``tenant_id``/``user_id``.  A native current snapshot is
    authoritative and is never migrated again.  Only a revision-0 legacy Session
    uses T021, and then only when no already projected ``migration`` was supplied.
    The function is read-only: it appends no Trace event, WorkingSet revision or
    cost entry.  Legacy slots are returned only as a detached read projection.
    """

    from ..session import migrate as session_migrate
    from ..session.store import InvestigationSessionStore, WorkingSetNotFound

    if isinstance(db_or_store, InvestigationSessionStore):
        store = db_or_store
    else:
        store = InvestigationSessionStore(
            db_or_store,
            tenant_id=str(tenant_id or ""),
            user_id=str(user_id or ""),
        )
    snapshot = store.current_working_set(str(investigation_id))
    if snapshot is None and migration is not None:
        if migration.working_set.investigation_id != str(investigation_id):
            raise WorkingSetNotFound()
        snapshot = migration.working_set
    if snapshot is None:
        if task_contract is None:
            raise WorkingSetNotFound()
        state = investigation_state
        if state is None:
            state = investigation_store.load(
                store.db,
                str(investigation_id),
                tenant_id=store.tenant_id,
                user_id=store.user_id,
            )
        migration = session_migrate.migrate_legacy_working_set(
            task_contract=task_contract,
            investigation_state=state,
            react_coverage=react_coverage,
            session_slots=session_slots,
            trace_cursor=trace_cursor,
            legacy_run_events=legacy_run_events,
            legacy_claims=legacy_claims,
            legacy_deliveries=legacy_deliveries,
            negative_memories=negative_memories,
            current_fingerprints=current_fingerprints,
            withdrawn_refs=withdrawn_refs,
            as_of=as_of,
        )
        snapshot = migration.working_set
    return session_migrate.inherit_working_set(
        snapshot,
        current_fingerprints=current_fingerprints,
        session_slots=session_slots,
        withdrawn_refs=withdrawn_refs,
        as_of=as_of,
        migration=migration,
        claims=claims,
        negative_memory_review=negative_memory_review,
        coverage_sources=coverage_sources,
    )


# Restoration and inheritance are the same read-only operation; the alias makes
# call sites that only recover a paused Session explicit without adding a writer.
restore_working_set = resume_working_set


__all__ = [
    "BUDGET_AXES",
    "BUDGET_AXIS_LABELS",
    "BUDGET_PRESETS",
    "INHERITED_FIELDS",
    "ITEM_LABELS",
    "NOT_INHERITED",
    "Projection",
    "ResumeResult",
    "interval_invalidation",
    "project_budget",
    "project_inherited",
    "resume_projection",
    "resume_working_set",
    "restore_working_set",
]
