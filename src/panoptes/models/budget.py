"""预算断路器与降级账簿。

**宪法 Principle V（诚实降级，NON-NEGOTIABLE）**：
- 超限时的降级链固定为「降 fps → 加大窗长 → 砍 P3 连续校验」；
- **每一次降级都必须登记**（触发原因 + 实际采用的参数），并进入报告；
- 绝不允许静默降级或把"配置降级后没检出"说成"没有异常"。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class DegradeStep(str, Enum):
    """降级链——顺序固定，不得跳序。"""

    REDUCE_FPS = "reduce_fps"
    """① 降低抽帧率。"""

    GROW_WINDOW = "grow_window"
    """② 加大窗口长度。"""

    DROP_CONTINUITY = "drop_continuity"
    """③ 砍掉 P3 连续校验（只保留 P2 聚焦审问）。"""


#: 降级链的严格执行顺序
DEGRADE_ORDER: list[DegradeStep] = [
    DegradeStep.REDUCE_FPS,
    DegradeStep.GROW_WINDOW,
    DegradeStep.DROP_CONTINUITY,
]


class DegradeEvent(BaseModel):
    """一次降级的完整记录——降级必须可追溯（SC-008）。

    `kind` 区分两类**性质不同**的降级，二者都必须出现在报告里，但不共用同一个链条：

    - `budget`：预算断路器触发的降级，按 `DEGRADE_ORDER` **严格顺序**推进，每档只用一次；
    - `payload`：载荷封顶触发的自动降档（如 P3 叙事档 90 帧上限倒推出的降 fps）。
      它是**单次调用的载荷约束**，与预算无关，因此不占用预算降级链的档位——
      混在一起会让"降级链是否按序执行"这件事无法核对。
    """

    model_config = ConfigDict(extra="forbid")

    step: DegradeStep
    kind: str = Field(default="budget", description="budget | payload")
    reason: str
    before: str
    after: str
    at_stage: str = ""
    over_calls: bool = False
    over_tokens: bool = False

    def describe_zh(self) -> str:
        tag = "" if self.kind == "budget" else "（载荷封顶）"
        return f"[{self.step.value}]{tag} {self.before} → {self.after}（原因：{self.reason}）"

    def describe_en(self) -> str:
        tag = "" if self.kind == "budget" else " (payload cap)"
        return f"[{self.step.value}]{tag} {self.before} -> {self.after} (reason: {self.reason})"


class BudgetLedger(BaseModel):
    """按"每分钟视频"计量的预算账簿（阈值来自 config，不在此硬编码）。"""

    model_config = ConfigDict(extra="forbid")

    video_duration_s: float = Field(gt=0.0)
    max_calls_per_minute: int = Field(gt=0)
    max_input_tokens_per_minute: int = Field(gt=0)
    min_call_budget: int = Field(default=0, ge=0)
    """短片额度下限（0 = 不设下限，严格按每分钟口径）。

    非 0 时表示"本文档的参考运行为短片兜底"——该下限是否生效会写进报告，
    避免"悄悄放宽预算"（宪法 Principle V 的精神：让步要声张）。"""

    min_token_budget: int = Field(default=0, ge=0)

    calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_windows: int = Field(default=0, ge=0)

    degradations: list[DegradeEvent] = Field(default_factory=list)
    skipped_stages: list[str] = Field(default_factory=list)
    exhausted: bool = False

    @property
    def duration_minutes(self) -> float:
        return max(self.video_duration_s / 60.0, 1e-6)

    @property
    def call_budget(self) -> int:
        return max(self.min_call_budget, int(round(self.max_calls_per_minute * self.duration_minutes)))

    @property
    def token_budget(self) -> int:
        return max(
            self.min_token_budget,
            int(round(self.max_input_tokens_per_minute * self.duration_minutes)),
        )

    @property
    def floor_applied(self) -> bool:
        """是否为短片启用了额度下限（进报告参数章节）。"""
        return (
            self.call_budget > int(round(self.max_calls_per_minute * self.duration_minutes))
            or self.token_budget
            > int(round(self.max_input_tokens_per_minute * self.duration_minutes))
        )

    @property
    def floor_note(self) -> str:
        if not self.floor_applied:
            return ""
        return (
            f"短片额度下限生效：调用额度 {self.call_budget} 次"
            f"（按每分钟口径仅 {int(round(self.max_calls_per_minute * self.duration_minutes))} 次），"
            f"token 额度 {self.token_budget}。原因：设计文档 §4 的每分钟上限与 §8 的实测参考"
            f"在短片口径下自相矛盾，本下限为显式校准（可配置）。"
        )

    @property
    def floor_note_en(self) -> str:
        if not self.floor_applied:
            return ""
        return (
            f"Short-clip budget floor applied: call budget {self.call_budget} "
            f"(the per-minute rule would allow only "
            f"{int(round(self.max_calls_per_minute * self.duration_minutes))}), "
            f"token budget {self.token_budget}. Reason: the per-minute cap in design "
            f"§4 and the reference run in §8 contradict each other for short clips; "
            f"this floor is an explicit, configurable calibration."
        )

    @property
    def calls_left(self) -> int:
        return max(0, self.call_budget - self.calls)

    @property
    def tokens_left(self) -> int:
        return max(0, self.token_budget - self.input_tokens)

    def record_call(self, input_tokens: int, output_tokens: int = 0) -> None:
        self.calls += 1
        self.input_tokens += max(0, input_tokens)
        self.output_tokens += max(0, output_tokens)

    def record_cache_hit(self) -> None:
        self.cached_windows += 1

    def over_budget(self) -> tuple[bool, bool]:
        """返回 (是否超调用限额, 是否超 token 限额)。"""
        return self.calls >= self.call_budget, self.input_tokens >= self.token_budget

    def can_afford(self, calls: int = 1, tokens: int = 0) -> bool:
        return (self.calls + calls) <= self.call_budget and (
            self.input_tokens + tokens
        ) <= self.token_budget

    def apply_next_degrade(self, at_stage: str = "") -> DegradeEvent | None:
        """按固定链推进一次**预算**降级；链尾已到则返回 None 并标记 exhausted。

        已用过的档位不重复使用——降级是单向的。注意 `used` 只统计 `kind == "budget"`
        的记录：载荷封顶降档不占用预算链条的档位。
        """
        used = {d.step for d in self.degradations if d.kind == "budget"}
        over_calls, over_tokens = self.over_budget()
        for step in DEGRADE_ORDER:
            if step in used:
                continue
            before_after = {
                DegradeStep.REDUCE_FPS: ("fps=10", "fps=6"),
                DegradeStep.GROW_WINDOW: ("window=5s", "window=8s"),
                DegradeStep.DROP_CONTINUITY: ("P3=on", "P3=off"),
            }[step]
            ev = DegradeEvent(
                step=step,
                kind="budget",
                reason="预算超限（调用次数或输入 token 触顶）",
                before=before_after[0],
                after=before_after[1],
                at_stage=at_stage,
                over_calls=over_calls,
                over_tokens=over_tokens,
            )
            self.degradations.append(ev)
            if step is DegradeStep.DROP_CONTINUITY:
                self.skipped_stages.append("P3")
            return ev
        self.exhausted = True
        return None

    def record_payload_downgrade(self, reason: str, before: str, after: str, at_stage: str) -> DegradeEvent:
        """登记一次**载荷封顶**降档（不占用预算降级链的档位）。"""
        ev = DegradeEvent(
            step=DegradeStep.REDUCE_FPS,
            kind="payload",
            reason=reason,
            before=before,
            after=after,
            at_stage=at_stage,
        )
        self.degradations.append(ev)
        return ev

    @property
    def budget_degradations(self) -> list[DegradeEvent]:
        return [d for d in self.degradations if d.kind == "budget"]

    @property
    def payload_degradations(self) -> list[DegradeEvent]:
        return [d for d in self.degradations if d.kind == "payload"]

    @property
    def budget_chain_in_order(self) -> bool:
        """预算降级链是否严格按 DEGRADE_ORDER 顺序推进（SC-008 的可核对判据）。"""
        steps = [d.step for d in self.budget_degradations]
        return steps == DEGRADE_ORDER[: len(steps)]

    def mark_skipped(self, stage: str, reason: str) -> None:
        """登记因预算未执行的阶段——不得静默丢弃（宪法 Principle V）。"""
        if stage not in self.skipped_stages:
            self.skipped_stages.append(stage)
        self.degradations.append(
            DegradeEvent(
                step=DegradeStep.DROP_CONTINUITY,
                reason=reason,
                before=f"{stage}=on",
                after=f"{stage}=off",
                at_stage=stage,
                over_calls=self.over_budget()[0],
                over_tokens=self.over_budget()[1],
            )
        )

    def summary(self) -> dict:
        return {
            "calls": self.calls,
            "calls_budget": self.call_budget,
            "input_tokens": self.input_tokens,
            "token_budget": self.token_budget,
            "output_tokens": self.output_tokens,
            "cached_windows": self.cached_windows,
            "degradations": [d.model_dump() for d in self.degradations],
            "skipped_stages": list(self.skipped_stages),
            "exhausted": self.exhausted,
            "floor_applied": self.floor_applied,
            "floor_note": self.floor_note,
        }
