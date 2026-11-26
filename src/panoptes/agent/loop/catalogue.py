"""能力目录（033 T013 / FR-006/007/008/025）。

**单一真相源**不是"再写一张表"，而是把已有事实投影成一份可消费的目录：

| 事实 | 唯一来源 |
|---|---|
| 原语枚举 | `agent/tools/__init__.PRIMITIVES` |
| 运行时状态 / 缺失原因 | `agent/tools/registry.STATUS` / `MISSING_REASON` |
| 能力 / 输入 / 成本 / 不可做什么 | `agent/roles/catalog.PRIMITIVE_SPECS` |
| 角色可用子集 | `agent/roles/catalog.role_ops` |
| 覆盖语义 / 层 / 域 | 本模块（新事实，不与上面重复） |

任何第二处维护同一事实都视为缺陷：`assert_consistency()` 与单测会失败。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from ..roles.catalog import PRIMITIVE_SPECS, role_ops
from ..tools import PRIMITIVES
from ..tools import registry as tools_registry

#: 原语 → 能力域（八域之一）。
DOMAIN: dict[str, str] = {
    "catalog": "find", "skim": "find",
    "scan": "see", "focus": "see",
    "track": "track", "measure": "see",
    "read_text": "see", "search_speech": "find",
    "revisit": "think", "ascend": "think",
    "review": "think", "answer": "manage", "trace": "track",
}

#: 原语 → 层（宪法 III：测量 / 语义 / 免费信号 / 编排）。
LAYER: dict[str, str] = {
    "catalog": "free_signal", "skim": "free_signal",
    "scan": "semantic", "focus": "semantic",
    "track": "measurement", "measure": "measurement",
    "read_text": "semantic", "search_speech": "semantic",
    "revisit": "semantic", "ascend": "free_signal",
    "review": "semantic", "answer": "orchestration", "trace": "orchestration",
}

#: 原语 → 它会写哪些覆盖分区（FR-011/023/102）。
COVERAGE: dict[str, tuple[str, ...]] = {
    "catalog": ("indexed",), "skim": ("indexed",),
    "scan": ("sampled",), "focus": ("inspected",),
    "track": ("measured",), "measure": ("measured",),
    "read_text": ("sampled",), "search_speech": ("indexed",),
    "revisit": ("inspected",), "ascend": (),
    "review": (), "answer": (), "trace": ("sampled", "measured", "inspected"),
}


#: 原语 → 工具卡成本（**估算**，用于规划与确认阈值；不是报价）。
#: 模型类按 42 token/帧（与 `loop/pipeline_tool` 同口径）；本地计算 tokens=0。
TOKEN_PER_FRAME = 42
COST: dict[str, dict[str, Any]] = {
    "catalog": {"tokens": 0, "wall_s": 2.0, "frames": 0, "small_model": False},
    "skim": {"tokens": 0, "wall_s": 2.0, "frames": 0, "small_model": False},
    "scan": {"tokens": 12 * TOKEN_PER_FRAME, "wall_s": 8.0, "frames": 12, "small_model": False},
    "focus": {"tokens": 8 * TOKEN_PER_FRAME, "wall_s": 6.0, "frames": 8, "small_model": False},
    "track": {"tokens": 0, "wall_s": 10.0, "frames": 60, "small_model": True},
    "measure": {"tokens": 0, "wall_s": 8.0, "frames": 60, "small_model": True},
    "read_text": {"tokens": 4 * TOKEN_PER_FRAME, "wall_s": 12.0, "frames": 4, "small_model": False},
    "search_speech": {"tokens": 0, "wall_s": 3.0, "frames": 0, "small_model": False},
    "revisit": {"tokens": 8 * TOKEN_PER_FRAME, "wall_s": 6.0, "frames": 8, "small_model": False},
    "ascend": {"tokens": 0, "wall_s": 0.0, "frames": 0, "small_model": False},
    "review": {"tokens": 2000, "wall_s": 6.0, "frames": 0, "small_model": False},
    "answer": {"tokens": 1200, "wall_s": 5.0, "frames": 0, "small_model": False},
    "trace": {"tokens": 24 * TOKEN_PER_FRAME, "wall_s": 25.0, "frames": 24, "small_model": True},
}

#: 原语 → 工具卡权限（全部只读；生产类工具后续按 spend/write 登记）。
PERMISSION: dict[str, str] = {op: "read" for op in PRIMITIVES}

#: 原语 → 产出证据形状（工具卡契约枚举）。
EVIDENCE: dict[str, str] = {
    "catalog": "timeline", "skim": "frames", "scan": "frames", "focus": "frames",
    "track": "timeline", "measure": "measurement", "read_text": "text",
    "search_speech": "text", "revisit": "frames", "ascend": "none",
    "review": "text", "answer": "text", "trace": "timeline",
}

#: 既有 `LAYER` 词汇 → 工具卡 `layer` 枚举（单一映射，不另造一套）。
_CARD_LAYER: dict[str, str] = {
    "free_signal": "free_signal",
    "measurement": "measurement",
    "semantic": "semantics",
    "orchestration": "platform",
}

#: 独立开关前缀（FR-099）：`PANOPTES_CAP_<OP>`，原语名转大写。
_SWITCH_PREFIX = "PANOPTES_CAP_"

#: 显式关闭的取值（大小写不敏感、忽略首尾空白）。其它值一律按**开启**处理：
#: 开关值拼错不应静默把能力关掉（宁可多跑，不可少说）。
_DISABLED_VALUES = frozenset({"0", "false", "off"})


def _switch_name(op: str) -> str:
    """能力开关的环境变量名（不对外暴露，避免第二套命名规则）。"""
    return f"{_SWITCH_PREFIX}{str(op).strip().upper()}"


def _switch_value(op: str, settings: Any = None) -> Any:
    """取开关原始值；`settings` 是映射时以映射为准（缺失 = 未设置）。

    `settings` 为 None 或非映射（例如 PlatformSettings 对象）时读进程环境变量——
    平台层不在这里反向依赖，能力目录只认一个开关来源。
    """
    name = _switch_name(op)
    if settings is None:
        return os.environ.get(name)
    if isinstance(settings, Mapping):
        return settings.get(name)
    getter = getattr(settings, "get", None)
    if callable(getter):
        try:
            return getter(name)
        except (KeyError, TypeError):
            return None
    return os.environ.get(name)


def enabled(op: str, settings: Any = None) -> bool:
    """该能力是否开启（033 T107 / FR-099）。

    - `PANOPTES_CAP_<OP>` 的值为 `0` / `false` / `off`（大小写不敏感、忽略空白）
      → 关闭；
    - 未设置 → 开启；其它值（包括拼错的值）→ 开启，不静默禁用。
    - 传 `settings` 映射时以映射为准，不读环境变量（便于测试与按 profile 注入）。

    开关只影响**产品是否暴露该能力**，不改变能力目录里的静态真相（状态仍由
    `tools_registry.STATUS` 决定）。
    """
    raw = _switch_value(op, settings)
    if raw is None:
        return True
    return str(raw).strip().lower() not in _DISABLED_VALUES


def disabled_ops(settings: Any = None) -> list[str]:
    """被开关关掉的原语，按 `PRIMITIVES` 顺序（确定性输出，便于写进产物）。"""
    return [op for op in PRIMITIVES if not enabled(op, settings)]


def _blocked_by(op: str, *, has_index: bool, has_vision: bool,
                has_ocr: bool, has_speech: bool) -> str:
    """运行时缺口：能力存在但当前素材/配置不满足时，必须说得出来（FR-008）。"""
    status = tools_registry.STATUS.get(op, "missing")
    if status == "missing":
        return str(tools_registry.MISSING_REASON.get(op, ("", ""))[0] or "未接线")
    if op in ("catalog", "skim") and not has_index:
        return "未建索引（可先建档）"
    if op in ("scan", "focus", "revisit") and not has_vision:
        return "未配置视觉档案（只能取像素，不能判读）"
    if op == "read_text" and not has_ocr:
        return "OCR 未接入"
    if op == "search_speech" and not has_speech:
        return "本版本没有音频管线"
    return ""


def catalog(lang: str = "zh") -> list[dict[str, Any]]:
    """完整目录：每个原语一行，含能力四要素、层/域/覆盖与当前状态。"""
    zh = str(lang).lower() != "en"
    out: list[dict[str, Any]] = []
    for op in PRIMITIVES:
        spec = PRIMITIVE_SPECS.get(op, {})
        status = tools_registry.STATUS.get(op, "missing")
        reason_zh, reason_en = tools_registry.MISSING_REASON.get(op, ("", ""))
        out.append({
            "op": op,
            "domain": DOMAIN.get(op, "think"),
            "layer": LAYER.get(op, "semantic"),
            "coverage": list(COVERAGE.get(op, ())),
            "cost_unit": spec.get("cost_unit", "unknown"),
            "capability": spec.get("capability_zh" if zh else "capability_en", ""),
            "input": spec.get("input_zh" if zh else "input_en", ""),
            "cannot": spec.get("cannot_zh" if zh else "cannot_en", ""),
            "status": status,
            "ready": status == "ready",
            "missing_reason": (reason_zh if zh else reason_en) if status == "missing" else "",
            "tool_card": tool_card(op, lang),
        })
    return out


def tool_card(op: str, lang: str = "zh") -> dict[str, Any]:
    """把既有事实投影成一张工具卡（v3 / FR-115 / SC-028）。

    唯一真相仍是 `roles/catalog.PRIMITIVE_SPECS` + 本模块的层/覆盖/成本表；
    本函数只是**装配**，不新增第二份能力描述。
    """
    zh = str(lang).lower() != "en"
    spec = PRIMITIVE_SPECS.get(op, {})
    coverage = COVERAGE.get(op, ())
    missing = tools_registry.MISSING_REASON.get(op, ("", ""))
    fallback = (missing[0] if zh else missing[1]) or (
        "该能力当前不可用；可先用相邻能力获取近似证据" if zh
        else "Unavailable; use an adjacent capability for approximate evidence")
    return {
        "name": op,
        "layer": _CARD_LAYER.get(LAYER.get(op, "semantic"), "platform"),
        "inputs": {"type": "object", "minProperties": 1},
        "cost": dict(COST.get(op, {"tokens": 0, "wall_s": 0.0, "frames": 0,
                                   "small_model": False})),
        "permission": PERMISSION.get(op, "read"),
        "coverage": {"lane": (coverage[0] if coverage else "none"), "density_fps": 0.0},
        "failure": {"code": "unavailable", "fallback": fallback},
        "evidence": {"shape": EVIDENCE.get(op, "none")},
        "not_capable": {"zh": spec.get("cannot_zh", ""), "en": spec.get("cannot_en", "")},
        "i18n": {"zh": spec.get("capability_zh", ""), "en": spec.get("capability_en", "")},
    }


#: 生产类工具（T150）：不在 `PRIMITIVES` 里，因为它们不是"看"的原语，而是
#: "交付/执行"的动作。每张卡仍按 `contracts/tool-card.json` 生成，成本/权限/降级
#: 三件事必须写全——模型据此决定要不要调用、要不要先确认。
PRODUCTION: dict[str, dict[str, Any]] = {
    "report_export": {
        "layer": "platform", "permission": "read", "lane": "none", "shape": "report",
        "cost": {"tokens": 0, "wall_s": 1.0, "frames": 0, "small_model": False},
        "failure": ("report_missing", "先跑一次全流程分析生成报告；不要用回答正文冒充报告文件",
                    "run the pipeline once to produce a report; never pass an answer off as a report file"),
        "not_capable": ("不能编造报告内容；只能导出这次任务真实写过的文件",
                        "cannot invent report content; only exports files this task really wrote"),
        "i18n": ("列出一个任务真实存在的报告文件（中/英）", "List the report files a task really has (zh/en)"),
    },
    "screenshot_bundle": {
        "layer": "platform", "permission": "read", "lane": "none", "shape": "frames",
        "cost": {"tokens": 0, "wall_s": 2.0, "frames": 0, "small_model": False},
        "failure": ("no_frames", "改用 run_pipeline 生成证据帧；不要用空白图充当截图",
                    "run the pipeline to produce evidence frames; never pass blank images off as screenshots"),
        "not_capable": ("只收任务目录里已有的证据帧，不新增取证、不生成新画面",
                        "only collects evidence frames that already exist; it does not look or render new frames"),
        "i18n": ("把任务的证据帧/标注图收成截图包并写 manifest", "Collect a task's evidence frames into a bundle with a manifest"),
    },
    "crop_window": {
        "layer": "platform", "permission": "write", "lane": "none", "shape": "annotation",
        "cost": {"tokens": 0, "wall_s": 8.0, "frames": 0, "small_model": False},
        "failure": ("ffmpeg_failed", "缩短窗口或去掉 region 重试；失败时不要给别的片段",
                    "retry with a shorter window or no region; never substitute another clip"),
        "not_capable": ("不做判读：只裁画面，不告诉你裁出来是什么",
                        "does not interpret: it only cuts pixels and cannot tell you what is in them"),
        "i18n": ("按时间窗（和画面区域）裁出一段可播放片段", "Cut a playable clip by time window (and picture region)"),
    },
    "skim_fast": {
        "layer": "free_signal", "permission": "write", "lane": "none", "shape": "frames",
        "cost": {"tokens": 0, "wall_s": 10.0, "frames": 0, "small_model": False},
        "failure": ("ffmpeg_failed", "改用 scan/zoom 逐帧看；不要用拼版断言没有事件",
                    "fall back to scan/zoom; never claim absence from a contact sheet"),
        "not_capable": ("均匀抽样会漏掉短事件；快放片段没有音轨",
                        "uniform sampling can miss short events; the fast clip has no audio"),
        "i18n": ("生成快放片段 + 缩略图拼版，用于快进/跳转", "Fast-playback clip plus a contact sheet for skimming"),
    },
    "bbox_overlay": {
        "layer": "measurement", "permission": "write", "lane": "none", "shape": "annotation",
        "cost": {"tokens": 0, "wall_s": 5.0, "frames": 0, "small_model": False},
        "failure": ("no_detections", "先调 detect_window 取检测框；没有框就不画",
                    "call detect_window first; without boxes there is nothing to draw"),
        "not_capable": ("不新增检测；像素框不是测量，也不证明身份或接触",
                        "adds no detections; pixel boxes are not measurements and prove neither identity nor contact"),
        "i18n": ("把已有检测框画到对应帧，产出标注图与 manifest", "Draw existing detection boxes onto frames, with a manifest"),
    },
    "render_hud": {
        "layer": "platform", "permission": "write", "lane": "none", "shape": "annotation",
        "cost": {"tokens": 0, "wall_s": 30.0, "frames": 0, "small_model": False},
        "failure": ("no_events", "先跑全流程分析得到已定型事件；没有事件不渲染 HUD",
                    "run the pipeline to get confirmed events; no events means no HUD"),
        "not_capable": ("只画已有事件；窗口内时间戳是片内时间，必须同时给绝对窗口",
                        "only draws existing events; window timestamps are window-relative, so quote the absolute window"),
        "i18n": ("把已定型事件渲染成 AR HUD 标注片段（P5 渲染器）", "Render confirmed events into an AR HUD clip (P5 renderer)"),
    },
    "build_index": {
        "layer": "platform", "permission": "write", "lane": "indexed", "shape": "timeline",
        "cost": {"tokens": 0, "wall_s": 30.0, "frames": 0, "small_model": False},
        "failure": ("media_missing", "先把视频文件放回本机或重新上传；不要假装已索引",
                    "restore the media file or re-upload; never pretend it is indexed"),
        "not_capable": ("只建时间索引，不做事件定性；索引就绪不等于看过内容",
                        "builds a time index only, not event conclusions; indexed is not inspected"),
        "i18n": ("为一条视频建分层时间索引（幂等，已就绪则跳过）", "Build a layered time index for one video (idempotent)"),
    },
    "run_stage": {
        "layer": "platform", "permission": "write", "lane": "indexed", "shape": "timeline",
        "cost": {"tokens": 0, "wall_s": 60.0, "frames": 0, "small_model": True},
        "failure": ("stage_error", "缺依赖时说明缺什么；换 run_pipeline 或先补权重",
                    "state the missing dependency; use run_pipeline or install the weights"),
        "not_capable": ("只跑一个阶段；失败留 failed，不会写成 ready",
                        "runs one stage only; failures stay failed and are never rewritten as ready"),
        "i18n": ("跑单个 BUILD 阶段（时基/分镜/检测/OCR/嵌入）", "Run one BUILD stage (timebase/shots/detect/OCR/embed)"),
    },
    "run_pipeline": {
        "layer": "platform", "permission": "spend", "lane": "none", "shape": "report",
        "cost": {"tokens": 336, "wall_s": 120.0, "frames": 8, "small_model": True},
        "failure": ("capability_gap", "按缺口给替代：换包/缩范围/只观察；不要拿默认管线顶替",
                    "offer alternatives per gap: another pack, a narrower scope, observation only"),
        "not_capable": ("不会在规划那一步提交；必须用户下一轮明确确认后才会计费执行",
                        "does not submit during planning; billing requires explicit user confirmation in a later turn"),
        "i18n": ("规划并（经用户确认后）提交整段分析任务", "Plan and (after user confirmation) submit a full pipeline task"),
    },
}


def production_card(name: str, lang: str = "zh") -> dict[str, Any] | None:
    """生产类工具卡（与 `contracts/tool-card.json` 同形）。"""
    meta = PRODUCTION.get(str(name))
    if meta is None:
        return None
    zh = str(lang).lower() != "en"
    failure, fallback_zh, fallback_en = meta["failure"]
    not_zh, not_en = meta["not_capable"]
    i18n_zh, i18n_en = meta["i18n"]
    return {
        "name": str(name),
        "layer": meta["layer"],
        "inputs": {"type": "object", "minProperties": 1},
        "cost": dict(meta["cost"]),
        "permission": meta["permission"],
        "coverage": {"lane": meta["lane"], "density_fps": 0.0},
        "failure": {"code": failure, "fallback": fallback_zh if zh else fallback_en},
        "evidence": {"shape": meta["shape"]},
        "not_capable": {"zh": not_zh, "en": not_en},
        "i18n": {"zh": i18n_zh, "en": i18n_en},
    }


def production_catalog(lang: str = "zh") -> list[dict[str, Any]]:
    """全部生产类工具卡（顺序固定，便于产物对比）。"""
    return [card for name in PRODUCTION if (card := production_card(name, lang)) is not None]


def by_op(op: str, lang: str = "zh") -> dict[str, Any] | None:
    for entry in catalog(lang):
        if entry["op"] == str(op):
            return entry
    return None


def projection(role_id: str = "investigator", lang: str = "zh") -> list[dict[str, Any]]:
    """角色子集投影：与 `role_ops()` 一致，不另维护第二份角色权限。"""
    allowed = set(role_ops(role_id))
    return [entry for entry in catalog(lang) if entry["op"] in allowed]


def runtime_snapshot(*, has_index: bool = False, has_vision: bool = False,
                     has_ocr: bool = False, has_speech: bool = False,
                     settings: Any = None, lang: str = "zh") -> dict[str, Any]:
    """按当前素材/配置给出可用性；缺口必须带原因（FR-008，宪法 IX）。

    被 `PANOPTES_CAP_<OP>` 关掉的能力即使依赖齐全也 `available=False`，且
    `blocked_by` 明确写"已关闭（开关名）"——开关状态同时进 `disabled` 字段，
    便于产物留痕与 A/B 回滚（FR-099）。
    """
    disabled = set(disabled_ops(settings))
    entries = []
    for entry in catalog(lang):
        op = entry["op"]
        if op in disabled:
            blocked = f"已关闭（{_switch_name(op)}）"
        else:
            blocked = _blocked_by(op, has_index=has_index, has_vision=has_vision,
                                  has_ocr=has_ocr, has_speech=has_speech)
        entries.append({**entry, "available": entry["status"] != "missing" and not blocked,
                        "blocked_by": blocked})
    return {
        "tools": entries,
        "ready": sum(1 for e in entries if e["available"]),
        "missing": sum(1 for e in entries if e["status"] == "missing"),
        # 开关关闭的能力也算 blocked（哪怕它本来 status=missing）：它现在是被
        # 显式关掉的，不应被读成"硬件缺失"。
        "blocked": sum(
            1 for e in entries
            if e["blocked_by"] and (e["op"] in disabled or e["status"] != "missing")),
        "disabled": [op for op in PRIMITIVES if op in disabled],
    }


def health() -> dict[str, Any]:
    """目录自检：声明数 == 有元数据数 == 有状态数。"""
    ops = set(PRIMITIVES)
    return {
        "declared": len(ops),
        "documented": len(ops & set(PRIMITIVE_SPECS)),
        "status_known": len(ops & set(tools_registry.STATUS)),
        "domain_known": len(ops & set(DOMAIN)),
        "layer_known": len(ops & set(LAYER)),
    }


def assert_consistency() -> None:
    """启动/测试用：任何一处漏登记都直接报错，而不是静默降级。"""
    problems = []
    h = health()
    for key, value in h.items():
        if key != "declared" and value != h["declared"]:
            problems.append(f"{key}={value} != declared={h['declared']}")
    # T139：每个原语必须写全“能力/输入/成本量纲/不可做什么”四要素（双语）。
    required = ("capability_zh", "capability_en", "input_zh", "input_en",
                "cost_unit", "cannot_zh", "cannot_en")
    for op in PRIMITIVES:
        spec = PRIMITIVE_SPECS.get(op, {})
        missing = [key for key in required if not str(spec.get(key) or "").strip()]
        if missing:
            problems.append(f"{op} missing descriptor fields: {missing}")
    if problems:
        raise ValueError("capability catalog inconsistent: " + "; ".join(problems))


__all__ = [
    "COVERAGE",
    "DOMAIN",
    "LAYER",
    "assert_consistency",
    "by_op",
    "catalog",
    "disabled_ops",
    "enabled",
    "health",
    "PRODUCTION",
    "production_card",
    "production_catalog",
    "projection",
    "runtime_snapshot",
]
