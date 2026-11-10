"""结构化能力缺口（033 T016 / FR-008/009 / 宪法 IX）。

缺能力时只回一句"不可用"是不够的：调用方（前端/CLI/模型）需要知道**缺哪个 op、
哪个端口、哪类知识**，以及**一条还能走的路**。这个模块只负责把缺口说清楚，
不负责决定"能不能做"——决定仍在分发/内核。

设计约束（与 `superpod/plan.CapabilityGap` 同精神，但不复制其实现）：

- `missing_knowledge` 允许为空字符串（表示"不是知识缺口"），但键必须存在；
- `alternatives` 至少一条，且必须带 `available`；没有可用替代时如实写
  `available=False`，不得拿"默认路径"冒充替代；
- 中英双语必填（宪法 IV）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..tools import registry as tools_registry


@dataclass(frozen=True)
class CapabilityGap:
    """一次能力缺口的机器可读描述。"""

    reason_code: str
    missing_op: str
    missing_port: str
    missing_knowledge: str
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    detail_zh: str = ""
    detail_en: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "reason_code": self.reason_code,
            "missing_op": self.missing_op,
            "missing_port": self.missing_port,
            "missing_knowledge": self.missing_knowledge,
            "alternatives": [dict(item) for item in self.alternatives],
            "detail_zh": self.detail_zh,
            "detail_en": self.detail_en,
        }


def catalog_build_out_of_scope() -> CapabilityGap:
    """超阈值视频需要先建档，但 CAT BUILD 尚未接入（P1/T023–T034）。

    这是当前最真实的缺口：不假装"已经建档"，也不拒绝服务；替代路径是
    **直接勘查**，并在答案里声明"未建档、可能漏掉长时段"。
    """
    return CapabilityGap(
        reason_code="catalog_build_out_of_scope",
        missing_op="catalog_build",
        missing_port="catalog/build",
        missing_knowledge="",
        alternatives=[
            {"action": "direct_pass", "available": True,
             "detail_zh": "先直接勘查；答案声明未建档、未看区间照实列出",
             "detail_en": "do a direct pass now; the answer must declare that no catalog "
                          "exists and list unwatched spans"},
            {"action": "build_catalog_first", "available": False,
             "detail_zh": "先建目录（P1 CAT 未接入，暂不可用）",
             "detail_en": "build the catalog first (P1 CAT is not wired yet)"},
        ],
        detail_zh="视频超过建档阈值且尚无目录；建档能力未接入，本次退化为直接勘查。",
        detail_en="The video exceeds the catalog threshold and has no catalog; catalog "
                  "build is not wired yet, so this run degrades to a direct pass.",
    )


def op_not_wired(op: str, *, lang: str = "zh") -> CapabilityGap:
    """某个原语未就绪时的结构化缺口（原因取自唯一真相源 registry）。"""
    op = str(op or "")
    status = tools_registry.STATUS.get(op, "missing")
    reason_zh, reason_en = tools_registry.MISSING_REASON.get(op, ("", ""))
    if status == "ready":
        detail_zh, detail_en = "该能力当前就绪；不应产生缺口", "the capability is ready"
    else:
        detail_zh = reason_zh or f"能力 {op} 未就绪（status={status}）"
        detail_en = reason_en or f"capability {op} is not ready (status={status})"
    return CapabilityGap(
        reason_code="capability_unavailable",
        missing_op=op,
        missing_port=op,
        missing_knowledge="",
        alternatives=[{
            "action": "sample_and_declare",
            "available": True,
            "detail_zh": "改用 scan 抽样并在答案声明未做该项测量/判读",
            "detail_en": "fall back to scan sampling and declare that the measurement/"
                         "reading was not performed",
        }],
        detail_zh=detail_zh,
        detail_en=detail_en,
    )


__all__ = ["CapabilityGap", "catalog_build_out_of_scope", "op_not_wired"]
