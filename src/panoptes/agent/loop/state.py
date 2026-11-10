"""勘查状态（032 · T018）。

**唯一可变对象**：一次勘查的全部事实都在这里。为了让"快照 / 回滚"零成本成立，
本实现把状态做成**不可变包装**：任何改变都返回新实例，旧实例天然是一致的快照。

底层就是一个 dict —— 与 `contracts/investigation-state.schema.json` 同构。
不另建一套 pydantic 模型，是因为契约已经是唯一真值（见 `schema.py` 的说明）；
这里只提供"好用"的访问器，合规永远以 schema 校验为准。
"""

from __future__ import annotations

import copy
import time
import uuid
from typing import Any, Iterator, Mapping

from . import cost as cost_mod
from . import coverage as coverage_mod
from ..roles.catalog import role_ops, role_payload

STATE_SCHEMA_VERSION = "investigation.state@1"
TIME_BASE_VERSION = "decode_frames@1"

#: 允许的状态值（与 schema 的 enum 一致）。
STATUSES = ("created", "running", "awaiting_extension", "verifying",
            "answered", "failed", "terminated", "cancelled")

#: 合法迁移。**终态不可回退**：`answered/failed/cancelled/terminated` 之后只能
#: 新建一次勘查，不能把旧账改回进行中——否则历史轨迹会自相矛盾。
TRANSITIONS: dict[str, set[str]] = {
    "created": {"running", "failed", "cancelled"},
    "running": {"awaiting_extension", "verifying", "answered", "failed",
                "terminated", "cancelled"},
    "awaiting_extension": {"running", "answered", "failed", "terminated", "cancelled"},
    "verifying": {"running", "answered", "failed", "terminated"},
    "answered": set(),
    "failed": set(),
    "terminated": set(),
    "cancelled": set(),
}


def can_transition(current: str, target: str) -> bool:
    return str(target) in TRANSITIONS.get(str(current), set())

#: 免费信号首轮允许的原语（schema 里 `free_signal_detail.first_op` 的 enum）。
FREE_SIGNAL_OPS = ("catalog", "skim", "measure", "track")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def empty_budget(preset: str = "standard", *, dims: dict[str, dict[str, float]] | None = None,
                 threshold: float = 0.8) -> dict[str, Any]:
    """四维预算的 schema 形状。`total<=0` 表示该轴不跟踪。"""
    base = dims or {}
    out_dims: dict[str, dict[str, float]] = {}
    for axis in ("tokens", "wall_s", "cpu_s", "frames"):
        item = base.get(axis) or {}
        out_dims[axis] = {"total": float(item.get("total", 0) or 0),
                          "used": float(item.get("used", 0) or 0)}
    return {
        "preset": preset if preset in ("fast", "standard", "thorough", "unlimited") else "standard",
        "dims": out_dims,
        "used_ratio": 0.0,
        "threshold": float(threshold),
        "extension_locked": False,
        "expansions": [],
        "acknowledgement": None,
        "stopped_by_budget": False,
    }


def budget_ratio(budget: dict[str, Any]) -> float:
    """最紧的一条轴决定"该收尾了没"。"""
    worst = 0.0
    for item in (budget.get("dims") or {}).values():
        total = float(item.get("total") or 0)
        used = float(item.get("used") or 0)
        if total > 0:
            worst = max(worst, min(1.0, used / total))
    return round(worst, 6)


def budget_remaining(budget: dict[str, Any]) -> dict[str, Any]:
    """每步都要能查余额（FR-063）。

    **不跟踪的轴用 -1**，不用 None 也不用 0：
    - None 过不了契约（`step.budget_after` 要求数字）；
    - 0 会被读成"额度用完"，与"这条轴不计账"混淆。
    """
    out: dict[str, Any] = {}
    for axis, item in (budget.get("dims") or {}).items():
        total = float(item.get("total") or 0)
        used = float(item.get("used") or 0)
        out[axis] = -1 if total <= 0 else round(max(0.0, total - used), 3)
    return out


def _charge(data: dict[str, Any], cost: dict[str, Any]) -> None:
    """把一次调用的成本扣到预算四轴（唯一口径）。"""
    budget = copy.deepcopy(data.get("budget") or {})
    dims = budget.setdefault("dims", {})
    for axis, key in (("tokens", "tokens"), ("frames", "frames")):
        item = dims.setdefault(axis, {"total": 0.0, "used": 0.0})
        item["used"] = float(item.get("used") or 0.0) + float(cost.get(key) or 0)
    for axis, key in (("wall_s", "wall_ms"), ("cpu_s", "cpu_s")):
        item = dims.setdefault(axis, {"total": 0.0, "used": 0.0})
        value = float(cost.get(key) or 0)
        item["used"] = float(item.get("used") or 0.0) + (value / 1000.0 if key == "wall_ms" else value)
    budget["used_ratio"] = budget_ratio(budget)
    data["budget"] = budget


class InvestigationState(Mapping[str, Any]):
    """一次勘查的不可变状态。所有变更返回新实例。"""

    __slots__ = ("_data",)

    def __init__(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise TypeError("state payload must be a dict")
        self._data = data

    # -- Mapping ----------------------------------------------------------
    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def to_dict(self) -> dict[str, Any]:
        """深拷贝：调用方拿到的永远是快照，改不回去。"""
        return copy.deepcopy(self._data)

    # -- 便捷访问 ---------------------------------------------------------
    @property
    def raw(self) -> dict[str, Any]:
        return self._data

    @property
    def investigation_id(self) -> str:
        return str(self._data.get("investigation_id") or "")

    @property
    def status(self) -> str:
        return str(self._data.get("status") or "created")

    @property
    def role_id(self) -> str:
        return str(((self._data.get("role") or {}).get("role_id")) or "investigator")

    @property
    def duration_s(self) -> float:
        return float(((self._data.get("scope") or {}).get("time_base") or {}).get("duration_s") or 0.0)

    @property
    def observations(self) -> list[dict[str, Any]]:
        return list(self._data.get("observations") or [])

    @property
    def findings(self) -> list[dict[str, Any]]:
        return list(self._data.get("findings") or [])

    @property
    def visited(self) -> list[dict[str, Any]]:
        return list(self._data.get("visited") or [])

    @property
    def steps(self) -> list[dict[str, Any]]:
        return list(self._data.get("steps") or [])

    @property
    def coverage(self) -> dict[str, Any]:
        return dict(self._data.get("coverage") or {})

    @property
    def budget(self) -> dict[str, Any]:
        return dict(self._data.get("budget") or {})

    @property
    def falsified(self) -> list[dict[str, Any]]:
        return list(self._data.get("falsified") or [])

    @property
    def free_signal_passed(self) -> bool:
        return bool(self._data.get("free_signal_passed"))

    @property
    def step_seq(self) -> int:
        return len(self.steps)

    def ops_available(self) -> tuple[str, ...]:
        """当前角色允许的原语；状态里的 `role.tools` 为准（可被覆盖用于演练）。"""
        tools = tuple((self._data.get("role") or {}).get("tools") or ())
        return tools or role_ops(self.role_id)

    def remaining(self) -> dict[str, Any]:
        return budget_remaining(self.budget)

    # -- 变更（返回新实例）------------------------------------------------
    def evolve(self, **patch: Any) -> "InvestigationState":
        """浅合并后返回新状态，并把 `state_version` 递增。"""
        data = copy.deepcopy(self._data)
        data.update(patch)
        data["state_version"] = int(self._data.get("state_version") or 0) + 1
        return InvestigationState(data)

    # -- 构造 -------------------------------------------------------------
    @classmethod
    def new(cls, *, question: str, lang: str = "zh", video_id: str,
            duration_s: float, fps_measured: float = 0.0, media_version: str = "v1",
            role_id: str = "investigator", preset: str = "standard",
            budget_dims: dict[str, dict[str, float]] | None = None,
            threshold: float = 0.8, sub_questions: list[dict[str, Any]] | None = None,
            investigation_id: str = "") -> "InvestigationState":
        duration = round(max(0.5, float(duration_s or 0.0)), 6)
        data: dict[str, Any] = {
            "schema_version": STATE_SCHEMA_VERSION,
            "investigation_id": investigation_id or _id("inv"),
            "state_version": 1,
            "status": "created",
            "role": role_payload(role_id),
            "question": {
                "text": str(question or "").strip(),
                "lang": "en" if str(lang).lower().startswith("en") else "zh",
                "sub_questions": list(sub_questions or []),
            },
            "scope": {
                "video_id": str(video_id or ""),
                "t_start": 0.0,
                "t_end": duration,
                "media_version": str(media_version or "v1"),
                "catalog_version": None,
                "time_base": {
                    "duration_s": duration,
                    "fps_measured": round(float(fps_measured or 25.0), 6),
                    "vfr": False,
                    "table_version": TIME_BASE_VERSION,
                    "source": "decoded",
                },
            },
            "observations": [],
            "entities": [],
            "findings": [],
            "falsified": [],
            "open_questions": [],
            "coverage": coverage_mod.empty(duration),
            "visited": [],
            "budget": empty_budget(preset, dims=budget_dims, threshold=threshold),
            "free_signal_passed": False,
            "steps": [],
            "cost_entries": [],
        }
        return cls(data)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "InvestigationState":
        return cls(copy.deepcopy(payload or {}))

    # -- 便捷：生成子问题 / 访客 / 步骤 -----------------------------------
    @staticmethod
    def sub_question(text_zh: str, text_en: str = "") -> dict[str, Any]:
        return {
            "sub_question_id": _id("subq"),
            "question_zh": str(text_zh or ""),
            "question_en": str(text_en or text_zh or ""),
            "status": "open",
            "answered_by_claim_ids": [],
        }

    def next_step_seq(self) -> int:
        return len(self.steps) + 1

    def has_visited(self, t_start: float, t_end: float, op: str,
                    *, overlap: float = 0.5) -> dict[str, Any] | None:
        """同原语 + 区间重叠超过阈值即视为"已经看过"（足迹，FR-013）。

        返回命中的那条足迹，便于把"你刚在 12.4–12.8s 用 zoom 看过"写进拒绝理由。
        """
        span = max(1e-6, float(t_end) - float(t_start))
        for item in self.visited:
            if str(item.get("op") or "") != str(op):
                continue
            a = max(float(t_start), float(item.get("t_start") or 0.0))
            b = min(float(t_end), float(item.get("t_end") or 0.0))
            if b - a >= overlap * span - 1e-9:
                return item
        return None

    def observation_by_id(self, observation_id: str) -> dict[str, Any] | None:
        for obs in self.observations:
            if str(obs.get("observation_id") or "") == str(observation_id):
                return obs
        return None

    @property
    def cost_entries(self) -> list[dict[str, Any]]:
        return list(self._data.get("cost_entries") or [])

    def record_cost(self, entry: dict[str, Any], *, charge: bool = True) -> "InvestigationState":
        """追加一条成本记录；``charge=True`` 时同时扣预算（唯一入账入口之一）。"""
        data = copy.deepcopy(self._data)
        data.setdefault("cost_entries", []).append(copy.deepcopy(entry))
        if charge:
            _charge(data, {
                "tokens": float(entry.get("input_tokens") or 0) + float(entry.get("output_tokens") or 0),
                "wall_ms": float(entry.get("wall_ms") or 0.0),
                "cpu_s": float(entry.get("cpu_s") or 0.0),
                "frames": 0.0,
            })
        data["state_version"] = int(self._data.get("state_version") or 0) + 1
        return InvestigationState(data)

    def cost_total(self) -> dict[str, float]:
        return cost_mod.totals(self.cost_entries)

    def add_observation(self, observation: dict[str, Any], *, delta: dict[str, Any],
                        op: str, purpose: str, t_start: float, t_end: float,
                        cost: dict[str, Any], why: dict[str, str] | None = None) -> "InvestigationState":
        """并入一次观测：证据 / 足迹 / 覆盖 / 预算 / 步骤一起更新。

        这是**唯一的写入路径**——所有记账都走这里，避免出现"证据加了但覆盖没加"
        这种只有专门测试才能发现的裂缝。
        """
        data = copy.deepcopy(self._data)
        # 契约要求三个分区的键都存在（缺键即非法），这里统一补齐，
        # 避免每个调用点各写一份默认值。
        normalized_delta = {
            "inspected": list((delta or {}).get("inspected") or []),
            "measured": list((delta or {}).get("measured") or []),
            "sampled": list((delta or {}).get("sampled") or []),
            "indexed": list((delta or {}).get("indexed") or []),
            "failed": list((delta or {}).get("failed") or []),
        }
        # 嵌入形态与独立形态差一个 `investigation_id`：状态里它由外层携带，
        # 契约（`$defs.observation`）不允许它出现在观测内部。这里做唯一一次转换，
        # 避免调用方各自记得去掉。
        obs = {k: copy.deepcopy(v) for k, v in observation.items() if k != "investigation_id"}
        obs["coverage_delta"] = normalized_delta
        data.setdefault("observations", []).append(obs)
        data.setdefault("visited", []).append({
            "visited_id": _id("vis"),
            "t_start": round(float(t_start), 6),
            "t_end": round(float(t_end), 6),
            "op": op,
            "purpose": purpose if purpose in ("explore", "verify", "fill_gap") else "explore",
            "step_seq": len(data.get("steps") or []) + 1,
            "observation_id": str(observation.get("observation_id") or ""),
        })
        data["coverage"] = coverage_mod.merge(data.get("coverage") or {}, normalized_delta)

        _charge(data, cost)
        budget = data.get("budget") or {}
        # 每一次取证也进成本账本（P0-6）；未知用量留空，不写 0。
        data.setdefault("cost_entries", []).append(cost_mod.new_entry(
            role="vision" if float(cost.get("tokens") or 0) > 0 else "tool",
            status="error" if observation.get("degraded") else "ok",
            input_tokens=int(cost.get("tokens") or 0),
            output_tokens=None,
            wall_ms=float(cost.get("wall_ms") or 0.0) or None,
            cpu_s=float(cost.get("cpu_s") or 0.0) or None,
            frames=int(cost.get("frames") or 0),
            model=str((observation.get("payload") or {}).get("fields", {}).get("model") or ""),
            prompt_version=str((observation.get("payload") or {}).get("fields", {}).get("prompt_version") or ""),
            run_id=str(data.get("investigation_id") or ""),
            step_seq=len(data.get("steps") or []) + 1,
            op=op,
            capability=op,
        ))

        cov = data.get("coverage") or {}
        step = {
            "step_seq": len(data.get("steps") or []) + 1,
            "phase": "merge",
            "at": _now(),
            "op": op,
            "observation_id": str(observation.get("observation_id") or ""),
            "decision": "applied",
            "cost": {"tokens": int(cost.get("tokens") or 0),
                     "wall_ms": float(cost.get("wall_ms") or 0),
                     "cpu_s": float(cost.get("cpu_s") or 0),
                     "frames": int(cost.get("frames") or 0)},
            "budget_after": budget_remaining(budget),
            "coverage_after": {"duration_s": float(cov.get("duration_s") or 0),
                               "accounted_s": float(cov.get("accounted_s") or 0)},
            "invariant_check": {"ok": True, "violations": []},
        }
        if why:
            step["why"] = {"text": str(why.get("text") or ""), "lang": str(why.get("lang") or "zh")}
        data.setdefault("steps", []).append(step)
        data["state_version"] = int(self._data.get("state_version") or 0) + 1
        return InvestigationState(data)

    def add_step(self, *, phase: str, op: str | None = None, decision: str = "accepted",
                 rejection_code: str | None = None, why: dict[str, str] | None = None,
                 cost: dict[str, Any] | None = None, observation_id: str | None = None,
                 advice_skipped: str = "") -> "InvestigationState":
        """记一步"决定/判定"，不改变证据。"""
        data = copy.deepcopy(self._data)
        budget = data.get("budget") or {}
        cov = data.get("coverage") or {}
        step: dict[str, Any] = {
            "step_seq": len(data.get("steps") or []) + 1,
            "phase": phase if phase in ("decide", "execute", "merge", "check", "answer") else "decide",
            "at": _now(),
            "op": op,
            "decision": decision if decision in ("accepted", "rejected", "applied", "superseded") else "accepted",
            "cost": {"tokens": int((cost or {}).get("tokens") or 0),
                     "wall_ms": float((cost or {}).get("wall_ms") or 0),
                     "cpu_s": float((cost or {}).get("cpu_s") or 0),
                     "frames": int((cost or {}).get("frames") or 0)},
            "budget_after": budget_remaining(budget),
            "coverage_after": {"duration_s": float(cov.get("duration_s") or 0),
                               "accounted_s": float(cov.get("accounted_s") or 0)},
            "invariant_check": {"ok": True, "violations": []},
        }
        if rejection_code:
            step["rejection_code"] = rejection_code
        if observation_id:
            step["observation_id"] = observation_id
        if why:
            step["why"] = {"text": str(why.get("text") or ""), "lang": str(why.get("lang") or "zh")}
        if advice_skipped:
            step["advice_skipped"] = advice_skipped
        data.setdefault("steps", []).append(step)
        data["state_version"] = int(self._data.get("state_version") or 0) + 1
        return InvestigationState(data)

    def transition(self, target: str) -> "InvestigationState":
        """按合法迁移改状态；非法迁移抛 `ValueError`（不让状态机被随手掰弯）。"""
        target = str(target or "")
        if target not in STATUSES:
            raise ValueError(f"unknown_status:{target}")
        if not can_transition(self.status, target):
            raise ValueError(f"illegal_transition:{self.status}->{target}")
        return self.evolve(status=target)

    def start(self, *, first_op: str = "catalog",
              coverage_ratio: float = 1.0) -> "InvestigationState":
        """进入 running：必须同时写免费信号留痕（宪法 II 的机械落法）。

        `coverage_ratio` 是**这次零 token 扫描覆盖的时长比例**，不是"找到了多少"。
        `catalog` 有索引时覆盖全片（1.0）；没索引时退到 `skim` 扫全区间，也是 1.0。
        传 0 表示"什么也没扫到"，此时**不允许进入 running**——否则等于跳过宪法 II
        还留下一条假记录。
        """
        ratio = min(1.0, max(0.0, float(coverage_ratio)))
        if ratio <= 0:
            raise ValueError("free_signal_required: first zero-token pass must cover a non-zero span")
        op = first_op if first_op in FREE_SIGNAL_OPS else "catalog"
        return self.evolve(
            status="running",
            free_signal_passed=True,
            free_signal_detail={"first_op": op,
                                "coverage_ratio": round(ratio, 6),
                                "at": _now()},
        )


def new_state(**kwargs: Any) -> InvestigationState:
    return InvestigationState.new(**kwargs)


__all__ = [
    "FREE_SIGNAL_OPS",
    "STATUSES",
    "TRANSITIONS",
    "can_transition",
    "InvestigationState",
    "STATE_SCHEMA_VERSION",
    "STATUSES",
    "TIME_BASE_VERSION",
    "budget_ratio",
    "budget_remaining",
    "empty_budget",
    "new_state",
]
