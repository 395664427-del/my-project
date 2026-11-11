"""交付物（deliverables）计划与门禁（033 v3 / 用户 2026-11-11 要求）。

用户要什么，回答就必须兑现什么：**截图 / 报告 / CV 标注（bbox）/ AR HUD / 片段 / 清单 / 卷宗**。
两条纪律：

1. **规划要早**：`requested()` 只识别"请求里显式说了"的交付物，作为**安全网下限**；
   真正的交付物清单由模型写进 `ToolPlan.outputs`（模型没写、但用户明确要的，按本函数补）。
2. **缺了要说**：`apply()` 只检查**实际产物**；缺项写进 `limitations` 与 `suggested_next`，
   禁止"用户要报告，回答一段话"这种静默降级（宪法 V）。

本模块是纯函数，不读库、不调模型、不写状态。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

#: 交付物枚举。`answer` 永远默认包含（回答本身也是交付物）。
DELIVERABLES: tuple[str, ...] = (
    "answer",
    "screenshots",
    "report",
    "bbox_overlay",
    "ar_hud",
    "clip",
    "table",
    "dossier",
)

#: 显式措辞 → 交付物。英文按小写匹配；中文原样包含。
_TERMS: dict[str, tuple[str, ...]] = {
    "screenshots": (
        "截图", "截屏", "证据图", "抓图", "给我图", "来几张图", "附截图", "截图给我",
        "screenshot", "screenshots", "evidence frame", "still image",
    ),
    "report": (
        "报告", "简报", "出具报告", "生成报告", "写一份报告", "完整报告", "出报告",
        "report", "write up", "dossier",
    ),
    "bbox_overlay": (
        "bbox", "检测框", "标注框", "画框", "框出来", "框出", "标注出来",
        "bounding box", "bounding boxes", "annotation box", "draw boxes",
    ),
    "ar_hud": (
        "ar hud", "arhud", "hud", "ar 标注", "ar标注", "叠加标注", "标注视频",
        "ar overlay", "annotated video", "hud overlay",
    ),
    "clip": (
        "片段", "剪一段", "截一段", "导出视频", "短视频", "clip", "cut a clip", "export video",
    ),
    "table": (
        "清单", "表格", "逐条", "列表", "明细", "table", "list them", "itemized",
    ),
    "dossier": ("卷宗", "dossier", "case file"),
}

#: 缺项时的双语说明与可执行替代路径（宪法 IX：缺什么、怎么做到）。
_MISSING: dict[str, dict[str, str]] = {
    "screenshots": {
        "zh": "本次只记录了取证窗口与时间点，**未生成截图文件**。",
        "en": "This run recorded evidence windows and timestamps, but **no screenshot files were produced**.",
        "alt_zh": "要截图请提交全流程分析：确认后会产出证据帧与截图包。",
        "alt_en": "Submit the full pipeline analysis to produce evidence frames and a screenshot bundle.",
        "action": "run_pipeline",
    },
    "report": {
        "zh": "本次是**观察结论**，未生成报告产物。",
        "en": "This answer is observational; **no report artifact was produced**.",
        "alt_zh": "要报告请提交全流程分析：确认后产出双语报告（含证据与已知局限）。",
        "alt_en": "Submit the full pipeline analysis to produce a bilingual report with evidence and limitations.",
        "action": "run_pipeline",
    },
    "bbox_overlay": {
        "zh": "本次**未生成 CV 检测框标注**。",
        "en": "**No CV bounding-box overlay was produced** in this run.",
        "alt_zh": "带框标注需要全流程分析：确认后会产出标注视频与截图。",
        "alt_en": "Box overlays require the full pipeline analysis, which produces annotated video and stills.",
        "action": "run_pipeline",
    },
    "ar_hud": {
        "zh": "本次**未生成 AR HUD 标注视频**。",
        "en": "**No AR HUD annotated video was produced** in this run.",
        "alt_zh": "要 AR HUD 标注请提交全流程分析，并在确认时保留标注产物。",
        "alt_en": "Submit the full pipeline analysis and keep the annotated artifacts at confirmation.",
        "action": "run_pipeline",
    },
    "clip": {
        "zh": "本次**未导出片段**。",
        "en": "**No clip was exported** in this run.",
        "alt_zh": "片段导出属于任务产物：提交全流程分析后可在产物中导出。",
        "alt_en": "Clip export is a task artifact: submit the full pipeline analysis and export from its artifacts.",
        "action": "run_pipeline",
    },
    "table": {
        "zh": "本次**没有输出结构化清单**。",
        "en": "**No structured list was produced** in this run.",
        "alt_zh": "可以要求逐条清单（实例 / 时间 / 证据帧），计数必须先有测量判据。",
        "alt_en": "Ask for an itemized list (instance / time / evidence frame); counting requires a measurement criterion first.",
        "action": "",
    },
    "dossier": {
        "zh": "本次**未生成卷宗**。",
        "en": "**No dossier was produced** in this run.",
        "alt_zh": "卷宗用于多视频联合调查：需要时请提交多视频分析。",
        "alt_en": "A dossier is for joint multi-video investigation; submit a multi-video analysis.",
        "action": "multi_video",
    },
}

#: 兼容别名（历史调用方）
FIRST_CLASS = DELIVERABLES


def requested(question: str) -> tuple[str, ...]:
    """请求里显式要求的交付物（有序、去重；`answer` 永远在内）。"""
    text = str(question or "").lower()
    found: list[str] = ["answer"]
    for name in DELIVERABLES:
        if name == "answer":
            continue
        if any(term in text for term in _TERMS.get(name, ())):
            found.append(name)
    return tuple(found)


def _as_artifacts(artifacts: Iterable[Mapping[str, Any]] | None) -> set[str]:
    kinds: set[str] = set()
    for item in artifacts or ():
        if isinstance(item, Mapping):
            kind = str(item.get("kind") or item.get("type") or "")
        else:  # 允许直接传 "report" 这类字符串
            kind = str(item)
        if kind:
            kinds.add(kind)
    return kinds


def enforce(
    answer: Mapping[str, Any],
    question: str,
    *,
    artifacts: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """检查实际交付；返回 `{requested, delivered, missing[], limitations[], suggested_next[]}`。

    只认**实际产物**：截图必须有可访问引用，报告/标注/HUD/片段必须有产物路径；
    观察窗口与时间点不算截图（这是本项目最容易被糊弄过去的一步）。
    """
    wanted = list(requested(question))
    delivered: set[str] = {"answer"}
    citations = answer.get("citations") or []
    if any(bool(item.get("accessible")) for item in citations if isinstance(item, Mapping)):
        delivered.add("screenshots")
    delivered |= _as_artifacts(artifacts)

    missing = [name for name in wanted if name not in delivered]
    limitations: list[str] = []
    suggested: list[dict[str, Any]] = []
    details: list[dict[str, str]] = []
    for name in missing:
        meta = _MISSING.get(name)
        if not meta:
            continue
        limitations.append(meta["zh"])
        details.append({"code": name, "zh": meta["zh"], "en": meta["en"]})
        if meta.get("action"):
            suggested.append({
                "zh": meta["alt_zh"],
                "en": meta["alt_en"],
                "action": meta["action"],
            })
    return {
        "requested": wanted,
        "delivered": sorted(delivered),
        "missing": details,
        "limitations": limitations,
        "suggested_next": suggested,
    }


def apply(
    answer: dict[str, Any],
    question: str,
    *,
    artifacts: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """把交付物检查写进回答（就地修改并返回检查结果）。

    - `answer["deliverables"]`：请求/已交付/缺失（双语），供前端与报告消费；
    - `limitations`：缺项的**中文**说明（沿用既有回答契约）；
    - `suggested_next`：可执行的替代路径（去重，保留已有建议）。
    """
    gate = enforce(answer, question, artifacts=artifacts)
    answer["deliverables"] = gate
    if gate["missing"]:
        limitations = list(answer.get("limitations") or [])
        for item in gate["missing"]:
            line = item["zh"]
            if line not in limitations:
                limitations.append(line)
        answer["limitations"] = limitations
        existing = [str(item.get("zh") or "") for item in answer.get("suggested_next") or []
                    if isinstance(item, Mapping)]
        suggestions = list(answer.get("suggested_next") or [])
        for item in gate["suggested_next"]:
            if item["zh"] not in existing:
                suggestions.append(item)
        answer["suggested_next"] = suggestions
    return gate


__all__ = ["DELIVERABLES", "FIRST_CLASS", "apply", "enforce", "requested"]
