"""两级模型路由（设计文档 §8「两级模型路由」）。

快模型（fast）承担全量粗筛与聚焦审问，强模型（strong）承担复核。模型名来自配置与
场景包，**不得硬编码进业务代码**——这样"换模型必须跑回归"（宪法 Principle VI）
才可操作：任何路由变更都会改变 `RunStats.models_used`，从而必须出对比表。
"""

from __future__ import annotations

from enum import Enum

from ..config import RunConfig


class Tier(str, Enum):
    FAST = "fast"
    STRONG = "strong"


class Stage(str, Enum):
    """管线阶段——用于决定档位与"叙事 vs 定性"的载荷模式。"""

    P0_PROFILE = "P0"
    P1_SWEEP = "P1"
    P2_FOCUS = "P2"
    P3_CONTINUITY = "P3"
    P4_MEASURE = "P4"
    P5_ANNOTATE = "P5"
    P6_REPORT = "P6"


def route(stage: Stage, cfg: RunConfig) -> str:
    """按阶段选模型。

    规则：连续校验（P3）与其它长上下文叙事型调用用强模型——它要给出"全片传记"并
    推翻窗口化的伪影结论，是本平台最需要"想清楚"的一次调用；粗筛与审问用快模型
    控成本。
    """
    if stage is Stage.P3_CONTINUITY:
        return cfg.strong_model
    return cfg.fast_model


def tier_of(stage: Stage) -> Tier:
    return Tier.STRONG if stage is Stage.P3_CONTINUITY else Tier.FAST
