"""原语端口（032 · T019）。

五个端口的**行为契约**：成功返回 `PortResult`；任何失败/缺失都返回
`PortResult.degraded(...)`，**绝不抛异常、绝不返回空结果冒充"没有"**。
这是宪法 V 在本层的形式化：失败必须与"没发现"可区分。

Null 实现让内核在没有模型、没有索引、没有测量引擎时仍然能跑——只是答案更小、
更多"看不清"。这比"跑不起来"诚实，也比"假装看过"安全。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class PortResult:
    """一次原语执行的结果。所有字段都能直接落成 `observation.schema.json`。"""

    ok: bool = False
    summary: str = ""
    quotes: list[str] = field(default_factory=list)
    fields: dict[str, Any] = field(default_factory=dict)
    frames: int = 0
    cost: dict[str, float] = field(default_factory=dict)
    coverage_delta: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    degraded: dict[str, str] | None = None
    source_kind: str = "vision"
    source_ref: str = ""
    lang: str = "zh"

    @classmethod
    def unavailable(cls, reason_code: str, *, zh: str, en: str, lang: str = "zh",
                    source_kind: str = "vision") -> "PortResult":
        """能力缺失/失败：**必须**同时给出双语原因，并落进 coverage.failed。"""
        return cls(ok=False, degraded={
            "reason_code": reason_code,
            "message_zh": zh,
            "message_en": en,
        }, source_kind=source_kind, lang=lang)

    @property
    def failed(self) -> bool:
        return self.degraded is not None


class Ports(Protocol):
    """五个端口。实现可以是真实适配器，也可以是 `NullPorts`。"""

    def catalog(self, *, span: dict[str, float], lang: str = "zh") -> PortResult: ...

    def skim(self, *, span: dict[str, float], cue: str, max_candidates: int = 5,
             lang: str = "zh") -> PortResult: ...

    def scan(self, *, span: dict[str, float], frames: int, fps: float,
             lang: str = "zh") -> PortResult: ...

    def focus(self, *, span: dict[str, float], frames: int, fps: float,
              roi: dict[str, float] | None, question: str, lang: str = "zh") -> PortResult: ...

    def track(self, *, span: dict[str, float], entity_id: str, classes: list[str],
              lang: str = "zh") -> PortResult: ...

    def measure(self, *, span: dict[str, float], metric: str, entities: list[str],
                lang: str = "zh") -> PortResult: ...

    def read_text(self, *, span: dict[str, float], frames: list[int],
                  roi: dict[str, float] | None, lang: str = "zh") -> PortResult: ...

    def search_speech(self, *, span: dict[str, float], query: str, max_hits: int,
                      lang: str = "zh") -> PortResult: ...

    def revisit(self, *, span: dict[str, float], note: str,
                previous_observation_id: str, lang: str = "zh") -> PortResult: ...

    def ascend(self, *, from_span: dict[str, float], parent_span: dict[str, float],
               reason_code: str, lang: str = "zh") -> PortResult: ...

    def review(self, *, finding_id: str, evidence_ids: list[str], question: str,
               lang: str = "zh") -> PortResult: ...


class NullPorts:
    """五个端口全桩：用来验证"循环本身"是否正确，不产生任何证据。

    每个方法都返回 `unavailable`，并带上具体缺什么——内核据此把覆盖记进
    `failed`，答案里就会写"这一段取证失败（能力未接入）"，而不是"没发现异常"。
    """

    def __init__(self, lang: str = "zh") -> None:
        self.lang = lang

    # -- 内部 -------------------------------------------------------------
    def _null(self, name: str, fmt: str) -> PortResult:
        return PortResult.unavailable(
            "unavailable",
            zh=f"{name} 端口未接入（null 模式，用于验证循环本身）",
            en=f"{name} port not wired (null mode; the loop itself is under test)",
            lang=self.lang, source_kind=fmt,
        )

    # -- 端口 -------------------------------------------------------------
    def catalog(self, *, span=None, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("目录", "catalog")

    def skim(self, *, span=None, cue="", max_candidates=5, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("候选检索", "retrieval")

    def scan(self, *, span=None, frames=0, fps=0.0, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("粗看", "vision")

    def focus(self, *, span=None, frames=0, fps=0.0, roi=None, question="", lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("精看", "vision")

    def track(self, *, span=None, entity_id="", classes=None, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("实体跟踪", "measure")

    def measure(self, *, span=None, metric="gap", entities=None, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("测量", "measure")

    def read_text(self, *, span=None, frames=None, roi=None, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("读字", "ocr")

    def search_speech(self, *, span=None, query="", max_hits=5, lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("语音检索", "speech")

    def revisit(self, *, span=None, note="", previous_observation_id="", lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("回看", "vision")

    def ascend(self, *, from_span=None, parent_span=None, reason_code="", lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("回粗", "catalog")

    def review(self, *, finding_id="", evidence_ids=None, question="", lang="zh") -> PortResult:  # noqa: ARG002
        return self._null("复核", "vision")


def timer() -> float:
    """墙钟计时起点。执行器用它算 `wall_ms`，不要在端口里各自计时。"""
    return time.perf_counter()


def elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 3)


__all__ = ["NullPorts", "PortResult", "Ports", "elapsed_ms", "timer"]
