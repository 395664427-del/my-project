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
        })
    return out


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
    "projection",
    "runtime_snapshot",
]
