"""深推理预算（012 FR-023–027）。

**为什么先写预算再写循环**：没有上界的“再看一轮”在长视频上可以无限运行，
而且每一轮都会产生真实的调用费用。这里把轮数、窗口数、帧数、视觉调用、token
与墙钟同时固定下来；任何一项触顶都终止循环，并把原因写进 trace。

预算不是评分器：它只回答“还能不能再看”，不回答“够不够”。后者在 `assess`。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 15 分钟以内按完整推理承诺；更长的视频走定向取证（spec §边界）。
LONG_VIDEO_THRESHOLD_S = 900.0


@dataclass(frozen=True)
class ReasoningBudget:
    """一次深推理的硬上界；默认值来自 research.md D10。"""

    rounds: int = 3
    windows_per_round: int = 3
    max_frames: int = 120
    frames_per_window: int = 10
    max_vision_calls: int = 12
    max_input_tokens: int = 80_000
    wall_s: float = 300.0
    #: 15–60 分钟视频允许额外一轮定位，但帧/调用上界不放大。
    long_video_rounds: int = 4

    @classmethod
    def from_settings(cls, settings=None) -> "ReasoningBudget":
        """从平台配置构造；没有配置对象时退回默认值（单测与 CLI 预览）。"""
        if settings is None:
            return cls()
        return cls(
            rounds=max(1, int(getattr(settings, "agent_reasoning_rounds", 3) or 3)),
            windows_per_round=max(1, int(
                getattr(settings, "agent_reasoning_windows_per_round", 3) or 3)),
            max_frames=max(1, int(getattr(settings, "agent_reasoning_max_frames", 120) or 120)),
            frames_per_window=max(1, int(
                getattr(settings, "agent_reasoning_frames_per_window", 10) or 10)),
            max_vision_calls=max(1, int(
                getattr(settings, "agent_reasoning_max_vision_calls", 12) or 12)),
            max_input_tokens=max(1_000, int(
                getattr(settings, "agent_reasoning_max_input_tokens", 80_000) or 80_000)),
            wall_s=max(1.0, float(
                getattr(settings, "agent_reasoning_wall_s", 300.0) or 300.0)),
            long_video_rounds=max(1, int(
                getattr(settings, "agent_reasoning_long_video_rounds", 4) or 4)),
        )

    def for_duration(self, duration_s: float | None) -> "ReasoningBudget":
        """按时长放宽轮数；帧与调用数不变（长视频不能靠多花 token 冒充看全）。"""
        if duration_s is not None and float(duration_s) > LONG_VIDEO_THRESHOLD_S:
            return self.__class__(**{**self.__dict__, "rounds": max(
                self.rounds, self.long_video_rounds)})
        return self

    def snapshot(self) -> dict:
        return {
            "rounds": self.rounds,
            "windows_per_round": self.windows_per_round,
            "max_frames": self.max_frames,
            "max_vision_calls": self.max_vision_calls,
            "max_input_tokens": self.max_input_tokens,
            "wall_s": self.wall_s,
        }


@dataclass
class BudgetLedger:
    """执行期计数；`exhausted()` 返回第一个触顶项，供终止原因使用。"""

    budget: ReasoningBudget
    rounds: int = 0
    frames: int = 0
    vision_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    amount: float = 0.0
    observations: int = 0
    started_at: float = 0.0
    ledger_notes: list[str] = field(default_factory=list)

    def start(self, now: float) -> None:
        self.started_at = float(now)

    def elapsed_s(self, now: float) -> float:
        return max(0.0, float(now) - self.started_at) if self.started_at else 0.0

    def can_start_round(self) -> bool:
        return self.rounds < self.budget.rounds

    def can_observe(self, frames: int = 1, calls: int = 1) -> bool:
        return (self.frames + max(0, frames) <= self.budget.max_frames
                and self.vision_calls + max(0, calls) <= self.budget.max_vision_calls)

    def record_round(self) -> None:
        self.rounds += 1

    def record_observe(self, *, frames: int, calls: int, input_tokens: int = 0,
                       output_tokens: int = 0, amount: float = 0.0,
                       observations: int = 0) -> None:
        self.frames += max(0, int(frames))
        self.vision_calls += max(0, int(calls))
        self.input_tokens += max(0, int(input_tokens))
        self.output_tokens += max(0, int(output_tokens))
        self.amount += max(0.0, float(amount))
        self.observations += max(0, int(observations))

    def exhausted(self, now: float) -> str:
        """返回触顶项（`""` = 未触顶）。

        顺序固定，便于日志对照：墙钟 → 轮数 → 帧数 → 视觉调用 → token。
        """
        if self.budget.wall_s > 0 and self.started_at and self.elapsed_s(now) >= self.budget.wall_s:
            return "wall_clock"
        if self.rounds >= self.budget.rounds:
            return "rounds"
        if self.frames >= self.budget.max_frames:
            return "frames"
        if self.vision_calls >= self.budget.max_vision_calls:
            return "vision_calls"
        if self.input_tokens >= self.budget.max_input_tokens:
            return "input_tokens"
        return ""

    def snapshot(self) -> dict:
        return {
            "rounds": self.rounds,
            "frames": self.frames,
            "vision_calls": self.vision_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "amount": round(self.amount, 6),
            "observations": self.observations,
            "budget": self.budget.snapshot(),
        }


def plan_budget_degradation(windows: list[dict], *, remaining_frames: int,
                            remaining_calls: int,
                            default_frames_per_call: int = 6) -> tuple[list[dict], int, list[dict]]:
    """Apply constitutional budget degradation without dropping any hit anchor.

    Order:
    1. reduce_fps (lower sampling density per window)
    2. merge_or_expand_windows (merge adjacent windows while keeping all anchors inside)
    3. skip_optional_continuous_validation (skip optional continuous validation/recheck)
    """
    if not windows:
        return [], max(1, int(default_frames_per_call)), []
    current = [dict(item) for item in windows]
    frames_per_call = max(1, int(default_frames_per_call))
    degradations: list[dict] = []

    if remaining_frames < len(current) * frames_per_call:
        frames_per_call = max(1, max(0, int(remaining_frames)) // max(1, len(current)))
        degradations.append({
            "code": "budget_reduce_fps",
            "action": "reduce_fps",
            "reason": "reduce_sampling_density",
            "step": "observe",
            "capability": "frame_sampler",
            "reason_text": {
                "zh": "帧预算受限：降低抽帧密度并保留候选锚点。",
                "en": "Frame budget constrained: reduced sampling density while preserving candidate anchors.",
            },
        })

    target_calls = max(1, int(remaining_calls))
    if remaining_calls < len(current) and len(current) > 1:
        current.sort(key=lambda item: float(item["start_s"]))
        while len(current) > target_calls and len(current) > 1:
            best_idx = min(
                range(len(current) - 1),
                key=lambda idx: float(current[idx + 1]["start_s"]) - float(current[idx]["end_s"]),
            )
            left = current[best_idx]
            right = current[best_idx + 1]
            left_anchor = (float(left.get("anchor_start_s", left["start_s"])),
                           float(left.get("anchor_end_s", left["end_s"])))
            right_anchor = (float(right.get("anchor_start_s", right["start_s"])),
                            float(right.get("anchor_end_s", right["end_s"])))
            anchors = list(left.get("merged_anchors") or [left_anchor]) + list(
                right.get("merged_anchors") or [right_anchor])
            merged = dict(left)
            merged["start_s"] = round(min(float(left["start_s"]), float(right["start_s"]), left_anchor[0], right_anchor[0]), 3)
            merged["end_s"] = round(max(float(left["end_s"]), float(right["end_s"]), left_anchor[1], right_anchor[1]), 3)
            merged["anchor_start_s"] = min(left_anchor[0], right_anchor[0])
            merged["anchor_end_s"] = max(left_anchor[1], right_anchor[1])
            merged["merged_anchors"] = anchors
            current[best_idx: best_idx + 2] = [merged]
        degradations.append({
            "code": "budget_merge_windows",
            "action": "merge_or_expand_windows",
            "reason": "merge_or_widen_windows",
            "step": "locate",
            "capability": "candidate_window",
            "reason_text": {
                "zh": "调用预算受限：合并/扩大候选窗口以减少调用且不丢命中锚点。",
                "en": "Call budget constrained: merged/widened candidate windows without dropping hit anchors.",
            },
        })

    if remaining_calls <= 1 or remaining_frames <= len(current):
        degradations.append({
            "code": "budget_skip_verification",
            "action": "skip_optional_continuous_validation",
            "reason": "skip_optional_verification",
            "step": "assess",
            "capability": "verification",
            "reason_text": {
                "zh": "预算接近上限：跳过可选连续校验与复核。",
                "en": "Near budget cap: skipped optional continuous validation and review.",
            },
        })

    return current, frames_per_call, degradations
