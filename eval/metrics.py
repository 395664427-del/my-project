"""评测指标（011 T126）：pass@k / pass^k 与基础比率。

pass@k 是“k 次里至少一次成功”；pass^k 是“k 次全部成功”。Agent 的稳定性应看
pass^k，不能只看最乐观的一次。
"""

from __future__ import annotations

import math


def pass_at_k(n: int, c: int, k: int) -> float:
    if n <= 0 or k <= 0 or k > n:
        raise ValueError("require 0 < k <= n")
    c = max(0, min(c, n))
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """无偏估计 P(k 次全部成功)：C(c,k)/C(n,k)。"""
    if n <= 0 or k <= 0 or k > n:
        raise ValueError("require 0 < k <= n")
    c = max(0, min(c, n))
    if c < k:
        return 0.0
    return math.comb(c, k) / math.comb(n, k)


def ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0
