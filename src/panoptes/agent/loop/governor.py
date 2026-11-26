"""四维软预算（032 · T010 / FR-014 / FR-044–048）。

**为什么不是"再来一个上限"**：本规格要拆掉的正是静默硬墙。Governor 的职责不是
拦住 agent，而是让"还能看多少"变成模型与用户都能看到的事实，并且在触顶时迫使
**显式二选一**（收尾 / 申请扩张），避免"悄悄停下"或"悄悄继续"。

四条设计约束：

1. **多轴而不是单轴**：真实成本 86% 是本地算力（P3∥P4），只数模型调用会误导决策；
2. **`total == 0` 表示"本轴不跟踪"**，不表示"没有额度"——否则离线/无模型的部署会
   把自己判成超预算；
3. **扩张必须留痕**：理由、增量、批准来源一起返回，调用方负责落 `run_events`；
4. **纯本地、无 I/O**：Governor 不认识 DB、HTTP 与模型，便于单测与回放。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: 五条轴。`calls` 是"外部动作次数"，与 `frames` 分开：一次调用可以带很多帧，
#: 一次本地测量可以零调用但很贵（cpu_s）。
AXES = ("tokens", "wall_s", "cpu_s", "frames", "calls")

#: 中文名，用于提示词与界面（宪法 IV 要求双语，英文在 `AXIS_EN`）。
AXIS_ZH = {
    "tokens": "模型 token",
    "wall_s": "墙钟秒",
    "cpu_s": "本地算力秒",
    "frames": "帧数",
    "calls": "外部调用次数",
}
AXIS_EN = {
    "tokens": "model tokens",
    "wall_s": "wall seconds",
    "cpu_s": "local compute seconds",
    "frames": "frames",
    "calls": "external calls",
}


@dataclass
class Axis:
    """一条预算轴：总量 + 已用。`total <= 0` 视为不跟踪。"""

    total: float = 0.0
    used: float = 0.0

    @property
    def tracked(self) -> bool:
        return self.total > 0

    @property
    def remaining(self) -> float:
        if not self.tracked:
            return float("inf")
        return max(0.0, self.total - self.used)

    @property
    def ratio(self) -> float:
        if not self.tracked:
            return 0.0
        return min(1.0, self.used / self.total)

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total if self.tracked else None,
            "used": self.used,
            "remaining": None if not self.tracked else round(self.remaining, 3),
            "ratio": round(self.ratio, 4),
        }


def parse_profiles(raw: str, default: float = 220_000.0) -> dict[str, int]:
    """把 `fast=120000,standard=220000,thorough=420000` 解析成 dict。

    解析失败不抛异常：预算配置写错不应该让整条勘查跑不起来，回退到默认档并在
    `Governor.warnings` 里留一条——但绝不静默当成"无限"。
    """
    out: dict[str, int] = {}
    for chunk in str(raw or "").split(","):
        name, _, value = chunk.partition("=")
        name, value = name.strip().lower(), value.strip()
        if not name or not value:
            continue
        try:
            out[name] = max(1, int(float(value)))
        except ValueError:
            continue
    if not out:
        out = {"fast": 120_000, "standard": int(default), "thorough": 420_000}
    return out


class Governor:
    """一次勘查的预算账本（纯本地对象，可序列化进状态）。"""

    def __init__(self, dims: dict[str, Axis], *, preset: str = "standard",
                 warn_ratio: float = 0.8, warnings: list[str] | None = None) -> None:
        self.dims: dict[str, Axis] = {name: dims.get(name, Axis()) for name in AXES}
        self.preset = str(preset or "standard")
        self.warn_ratio = float(warn_ratio or 0.8)
        self.warnings: list[str] = list(warnings or [])
        self.expansions: list[dict[str, Any]] = []
        #: 取证预算的「为什么是这个次数」快照（T-20261110-02）；只读展示。
        self.evidence_budget: dict[str, Any] = {}

    # -- 构造 ---------------------------------------------------------------
    @classmethod
    def from_settings(cls, settings: Any, *, preset: str | None = None) -> "Governor":
        """按"三档预设 + 时长"构造。缺配置时用安全默认，并在 warnings 里说明。"""
        warnings: list[str] = []
        name = str(preset or "standard").strip().lower()
        profiles = parse_profiles(getattr(settings, "investigation_budget_tokens", ""))
        if name == "unlimited":
            tokens = 0  # 不跟踪
        else:
            if name not in profiles:
                warnings.append(f"unknown_preset:{name}→standard")
                name = "standard"
            tokens = float(profiles.get(name, 220_000))
        dims = {
            "tokens": Axis(total=tokens),
            "wall_s": Axis(total=float(getattr(settings, "investigation_budget_wall_s", 600.0) or 0)),
            "cpu_s": Axis(total=float(getattr(settings, "investigation_budget_cpu_s", 300.0) or 0)),
            "frames": Axis(total=float(getattr(settings, "investigation_budget_frames", 400) or 0)),
            "calls": Axis(),
        }
        return cls(dims, preset=name,
                   warn_ratio=float(getattr(settings, "investigation_budget_warn_ratio", 0.8) or 0.8),
                   warnings=warnings)

    @classmethod
    def for_evidence(cls, settings: Any, *, duration_s: float = 0.0,
                     tier: str = "standard") -> "Governor":
        """ReAct 取证环的轻量预算：只跟踪"次数 + 帧数"。

        这是 T011 用来替代 `agent_runtime.py` 里硬编码 3 的适配器：轴名与主预算
        一致，所以轨迹与界面不需要两套读法。

        T-20261110-02：次数改为「视频时长比例 × 用户档位」，并由
        `loop.runtime.for_video()` 保证下限（1 次全片 motion_map + 若干次 scan），
        不再是一个与视频长度无关的固定值。
        """
        from .runtime import for_video

        budget = for_video(duration_s, tier=tier, settings=settings)
        # `agent_max_evidence_calls` 仍是显式硬顶（测试/部署可用它降预算）；
        # 默认值现在与 `agent_evidence_calls_cap` 对齐（24），所以按时长比例算出的
        # 预算不会被旧的 12 次默认值悄悄腰斩。
        legacy_cap = int(getattr(settings, "agent_max_evidence_calls", 0) or 0)
        calls = budget.calls if legacy_cap <= 0 else min(budget.calls, legacy_cap)
        calls = max(1, calls)
        per_call = budget.frames_per_call
        dims = {
            "calls": Axis(total=float(calls)),
            "frames": Axis(total=float(max(1, calls) * max(1, per_call))),
        }
        governor = cls(dims, preset="evidence", warn_ratio=0.8, warnings=[])
        snapshot = budget.as_dict()
        snapshot["calls"] = int(calls)
        snapshot["frames"] = int(dims["frames"].total)
        governor.evidence_budget = snapshot
        return governor

    # -- 查询 ---------------------------------------------------------------
    def used(self, axis: str) -> float:
        return self.dims.get(axis, Axis()).used

    def remaining(self, axis: str) -> float:
        return self.dims.get(axis, Axis()).remaining

    def can_afford(self, **need: float) -> tuple[bool, str]:
        """返回 `(是否够, 不够的轴)`。任何一条跟踪中的轴不足即拒绝。"""
        for axis, amount in need.items():
            dim = self.dims.get(axis)
            if dim is None or not dim.tracked:
                continue
            try:
                want = float(amount)
            except (TypeError, ValueError):
                continue
            if want > dim.remaining + 1e-9:
                return False, axis
        return True, ""

    def used_ratio(self) -> float:
        """所有跟踪轴的已用比例取最大——最紧的那条轴决定"该收尾了没"。"""
        ratios = [d.ratio for d in self.dims.values() if d.tracked]
        return max(ratios) if ratios else 0.0

    def should_warn(self) -> bool:
        return self.used_ratio() >= self.warn_ratio

    def tightest(self) -> str:
        tracked = [(d.ratio, name) for name, d in self.dims.items() if d.tracked]
        return max(tracked)[1] if tracked else ""

    # -- 记账 ---------------------------------------------------------------
    def charge(self, **used: float) -> None:
        """记一笔。未知轴或负值忽略，不抛异常（记账不该让执行失败）。"""
        for axis, amount in used.items():
            dim = self.dims.get(axis)
            if dim is None:
                continue
            try:
                delta = float(amount)
            except (TypeError, ValueError):
                continue
            if delta > 0:
                dim.used += delta

    def extend(self, *, reason_zh: str, reason_en: str, approved_by: str = "user",
               **delta: float) -> dict[str, Any]:
        """申请扩张：记录理由与增量。**不改变"是否允许"**——允许与否由上层的配额决定。"""
        applied: dict[str, float] = {}
        for axis, amount in delta.items():
            dim = self.dims.get(axis)
            if dim is None:
                continue
            try:
                value = float(amount)
            except (TypeError, ValueError):
                continue
            if value <= 0:
                continue
            if not dim.tracked:
                # 原本不跟踪的轴被显式扩张 → 从"不跟踪"变成"有限"，这是收紧，
                # 直接按增量作为总量更安全。
                dim.total = dim.used + value
            else:
                dim.total += value
            applied[axis] = value
        record = {
            "reason_zh": reason_zh, "reason_en": reason_en,
            "approved_by": approved_by, "delta": applied,
            "at_ratio": round(self.used_ratio(), 4), "preset": self.preset,
        }
        self.expansions.append(record)
        return record

    # -- 出口 ---------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        """给状态、提示词与界面用的快照。模型据此规划"还能看几个窗口"。"""
        return {
            "preset": self.preset,
            "dims": {name: dim.as_dict() for name, dim in self.dims.items()},
            "used_ratio": round(self.used_ratio(), 4),
            "warn_ratio": self.warn_ratio,
            "should_warn": self.should_warn(),
            "tightest": self.tightest(),
            "expansions": list(self.expansions),
            "warnings": list(self.warnings),
        }

    def hint(self, lang: str = "zh") -> str:
        """拼在工具返回里的一句话。模型看到剩余量，才会做取舍。"""
        parts = []
        for name, dim in self.dims.items():
            if not dim.tracked:
                continue
            label = AXIS_ZH[name] if lang != "en" else AXIS_EN[name]
            parts.append(f"{label} {dim.remaining:g}/{dim.total:g}")
        if not parts:
            return "预算：不跟踪 / budget: untracked"
        head = "预算剩余" if lang != "en" else "budget left"
        return f"{head}: " + ", ".join(parts)


__all__ = ["AXES", "AXIS_EN", "AXIS_ZH", "Axis", "Governor", "parse_profiles"]
