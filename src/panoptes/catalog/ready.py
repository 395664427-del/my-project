"""目标驱动的目录就绪判定（033 · T033 · FR-049 / FR-008 / FR-009 · SC-026）。

`ready_for(goal)` 回答的是"**这个目标**需要哪些 stage、现在缺什么"，不是全局
`status=ready`：分镜 ready 不代表 ASR ready；全片有索引不代表当前目标能回答。

四条纪律：

1. **缺什么就列什么**：`ready=False` 时 `missing` 必须逐项列出缺失/失败/过期 stage
   的状态与双语补建提示；**不得静默 direct**。
2. **direct_pass 只是兜底**：`alternative` 永远可用（可以直接看原片），但要明说它只
   覆盖抽样/单窗口、不能回答跨时问题——它不是目录查询的等价替代。
3. **状态不可信时如实说**：目录状态文件损坏 → 所需 stage 一律 `unknown`，提示先修复；
   不把"读不出来"当成 ready。
4. **产物缺失也要算没就绪**（调用方传 `artifacts` 时）：状态说 ready 但
   `<root>/artifacts/<name>.json` 不存在 → `artifact_missing`，需重建该 stage。
"""

from __future__ import annotations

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

#: 从未建过时"要补什么"的双语提示（按 stage）。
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

#: stage 产物名（与 `artifacts.py` 的 `<root>/artifacts/<name>.json` 对齐）。
_ARTIFACT_NAMES: dict[str, str] = {
    "timebase": "timebase",
    "shots": "shots",
    "tracks": "tracks",
    "ocr": "ocr",
    "asr": "asr",
}


def _build_hint(stage: str) -> tuple[str, str]:
    return _BUILD_HINTS.get(
        stage,
        (f"补建 stage：{stage}", f"build the stage: {stage}"),
    )


def _status_hint(stage: str, record: StageRecord | None) -> tuple[str, str]:
    """按记录状态给双语提示；`None` 表示从未建过。"""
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
        return ("上次没跑完（进程中断）：需要重跑该 stage",
                "the last run did not finish (interrupted): rerun this stage")
    if status == "ready":
        return ("已就绪", "ready")
    return (f"状态未知（{status}）：先检查目录状态文件", f"unknown status ({status}): check the catalog state file")


def _alternative(ready: bool, missing: list[dict[str, Any]]) -> dict[str, Any]:
    """兜底路径：direct_pass 永远可用，但只覆盖抽样/单窗口，替代不了目录。"""
    if ready:
        detail_zh = ("所需 stage 均已就绪：可直接查询目录（索引级结论，不是逐帧看画面）；"
                     "direct_pass 仍可用，但没有必要")
        detail_en = ("all required stages are ready: query the catalog directly (index-level, "
                     "not frame-by-frame inspection); direct_pass is still possible but unnecessary")
    else:
        gaps = "、".join(f"{item['stage']}({item['status']})" for item in missing)
        detail_zh = (f"可改用 direct_pass 直接看原片兜底，但只覆盖抽样/单窗口，不能回答跨时问题；"
                     f"建议先补建：{gaps}")
        detail_en = (f"direct_pass can watch the source directly as a fallback, but it only covers "
                     f"samples/single windows and cannot answer cross-time questions; build first: "
                     f"{gaps}")
    return {
        "action": "direct_pass",
        "available": True,
        "detail_zh": detail_zh,
        "detail_en": detail_en,
    }


def ready_for(goal: str, store: CatalogStore, *,
              artifacts: ArtifactStore | None = None) -> dict[str, Any]:
    """这个目标现在能不能直接查目录；不能则列出缺什么（**绝不静默 direct**）。

    参数：
    - `goal`：目标名，必须是 `GOAL_STAGES` 的键（`locate/timeline/measure/count/
      read_text/speech/reference`）；未知直接 `ValueError`，不猜；
    - `store`：`CatalogStore`（读逐 stage 状态）；
    - `artifacts`：可选，传入则额外校验产物文件是否存在（状态 ready 但产物被删 →
      `artifact_missing`）。
    """
    key = str(goal or "").strip().lower()
    if key not in GOAL_STAGES:
        supported = "/".join(GOAL_STAGES)
        raise ValueError(f"未知 goal {goal!r}；支持：{supported}")
    required = GOAL_STAGES[key]
    try:
        records = store.records()
        store_error = ""
    except CatalogError as exc:
        # 状态文件坏了：不把任何 stage 当成 ready，也不假装知道版本。
        records = {}
        store_error = f"{type(exc).__name__}: {exc}"
    ready_stages: list[str] = []
    missing: list[dict[str, Any]] = []
    for stage in required:
        record = records.get(stage)
        status = record.status.value if record is not None else "missing"
        if store_error:
            status = "unknown"
            hint_zh = f"目录状态读不出来（{store_error[:120]}）：先修复目录状态或重建"
            hint_en = (f"catalog state is unreadable ({store_error[:120]}): repair or rebuild "
                       "the catalog state first")
        elif status == "ready" and artifacts is not None:
            name = _ARTIFACT_NAMES.get(stage, stage)
            if not artifacts.exists(name):
                status = "artifact_missing"
                hint_zh = f"状态说 ready，但产物 artifacts/{name}.json 不见了：需要重建该 stage"
                hint_en = (f"state says ready but artifacts/{name}.json is missing: rebuild "
                           "this stage")
                hint_zh_base, hint_en_base = _build_hint(stage)
                hint_zh = f"{hint_zh}；{hint_zh_base}"
                hint_en = f"{hint_en}; {hint_en_base}"
            else:
                ready_stages.append(stage)
                continue
        elif status == "ready":
            ready_stages.append(stage)
            continue
        else:
            hint_zh, hint_en = _status_hint(stage, record)
        missing.append({"stage": stage, "status": status,
                        "hint_zh": hint_zh, "hint_en": hint_en})
    ready = not missing
    return {
        "goal": key,
        "ready": ready,
        "required": list(required),
        "ready_stages": ready_stages,
        "missing": missing,
        "alternative": _alternative(ready, missing),
    }


__all__ = ["GOAL_STAGES", "ready_for"]
