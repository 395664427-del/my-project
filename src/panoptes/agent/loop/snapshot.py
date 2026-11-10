"""快照与回滚（032 · T026 / FR-061）。

**为什么回滚是可行的**：状态是不可变的（`InvestigationState` 每次变更返回新实例），
所以"快照"只是保存引用，不用序列化、不用深拷贝。十几 KB 的对象保留十几份，
代价可以忽略。

**为什么最多重试一次**：偶发错误（端口抖动、单步解析失败）值得再试；系统性错误
（账本结构本身错了）重试只会把失败推迟。第二次数不出来就终止，并报出违反项。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .invariants import InvariantError, check_all
from .state import InvestigationState

#: 保留多少份历史快照。勘查步数通常 < 40，留 64 足够且内存无压力。
KEEP = 64


@dataclass
class Snapshots:
    """一次勘查的一致点序列。最后一项永远是"最近一次校验通过"的状态。"""

    items: list[InvestigationState] = field(default_factory=list)
    retries: int = 0

    def push(self, state: InvestigationState) -> InvestigationState:
        """记录一个一致点。调用方必须保证 state 已通过校验。"""
        self.items.append(state)
        if len(self.items) > KEEP:
            self.items = self.items[-KEEP:]
        return state

    @property
    def last(self) -> InvestigationState | None:
        return self.items[-1] if self.items else None

    def rollback(self) -> InvestigationState | None:
        """回到上一个一致点（丢弃最后一项）。"""
        if len(self.items) <= 1:
            return self.last
        self.items.pop()
        return self.last

    def can_retry(self, limit: int = 1) -> bool:
        return self.retries < max(0, int(limit))


def commit(state: InvestigationState, snapshots: Snapshots) -> tuple[InvestigationState, list[dict]]:
    """校验后提交到快照链。返回 `(state, violations)`；违反时**不推进**快照。"""
    issues = check_all(state)
    if issues:
        return state, issues
    snapshots.push(state)
    return state, []


def recover(state: InvestigationState, snapshots: Snapshots, *,
            retry_limit: int = 1) -> tuple[InvestigationState | None, str]:
    """回滚并（最多一次）重试。

    返回 `(可继续的状态, 失败原因)`；原因为空表示成功回到一致点。
    """
    if not snapshots.can_retry(retry_limit):
        return None, "rollback_exhausted"
    snapshots.retries += 1
    back = snapshots.rollback()
    if back is None:
        return None, "no_consistent_snapshot"
    issues = check_all(back)
    if issues:
        return None, "rollback_target_inconsistent"
    return back, ""


def attempt(state: InvestigationState, snapshots: Snapshots, *,
            retry_limit: int = 1) -> tuple[InvestigationState | None, str, list[dict]]:
    """提交失败就走一次回滚；成功返回 `(state, "", [])`。"""
    committed, issues = commit(state, snapshots)
    if not issues:
        return committed, "", []
    recovered, reason = recover(state, snapshots, retry_limit=retry_limit)
    return recovered, reason or "invariant_violated", issues


__all__ = ["KEEP", "Snapshots", "attempt", "commit", "recover"]


def raise_invariant(issues: list[dict]) -> None:  # pragma: no cover - 便捷包装
    if issues:
        raise InvariantError(issues)
