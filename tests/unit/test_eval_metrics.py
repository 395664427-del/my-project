"""011 单元：pass@k / pass^k 指标。"""

from __future__ import annotations

import pytest

from eval.metrics import pass_at_k, pass_hat_k, ratio


def test_pass_hat_k_requires_all_trials() -> None:
    assert pass_hat_k(10, 10, 3) == 1.0
    assert pass_hat_k(10, 2, 3) == 0.0
    assert pass_hat_k(10, 3, 2) == pytest.approx(3 / 45)


def test_pass_at_k_is_at_least_once() -> None:
    assert pass_at_k(10, 0, 3) == 0.0
    assert pass_at_k(10, 10, 3) == 1.0
    assert pass_at_k(10, 1, 3) == pytest.approx(0.3)


def test_invalid_k() -> None:
    with pytest.raises(ValueError):
        pass_at_k(2, 1, 3)
    with pytest.raises(ValueError):
        pass_hat_k(0, 0, 1)
    assert ratio(0, 0) == 0.0
