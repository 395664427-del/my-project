"""限流与熔断：退避重试、熔断打开/半开、错误分类。"""

from __future__ import annotations

import pytest

from panoptes.agent.superpod.pools import (CircuitBreaker, RetryPolicy, classify_error,
                                           retry_call)


class _429(RuntimeError):
    status_code = 429


class _500(RuntimeError):
    status_code = 500


def test_rate_limit_is_retried_then_succeeds():
    calls = {"n": 0}
    sleeps = []

    def fn():
        calls["n"] += 1
        if calls["n"] == 1:
            raise _429("429 rate limited")
        return "ok"

    result = retry_call(fn, policy=RetryPolicy(attempts=2, base_delay_s=0.01),
                        sleep=sleeps.append)
    assert result == "ok"
    assert calls["n"] == 2
    assert sleeps and sleeps[0] > 0


def test_parse_error_is_not_retried():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        raise ValueError("cannot parse json")

    with pytest.raises(ValueError):
        retry_call(fn, policy=RetryPolicy(attempts=3, base_delay_s=0.0),
                   sleep=lambda _s: None)
    assert calls["n"] == 1


def test_breaker_opens_and_half_opens():
    clock = lambda: 0.0  # noqa: E731
    breaker = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=clock)
    assert breaker.allow()
    breaker.failure()
    breaker.failure()
    assert breaker.snapshot()["state"] == "open"
    assert not breaker.allow()

    def later():
        return 20.0

    breaker.clock = later
    assert breaker.allow()
    assert breaker.snapshot()["state"] == "half_open"
    breaker.success()
    assert breaker.snapshot()["state"] == "closed"


def test_error_classification_is_seven_state():
    assert classify_error(_429("rate limited")) == "rate_limited"
    assert classify_error(TimeoutError("timeout")) == "timeout"
    assert classify_error(ValueError("bad json")) == "parse_error"
    assert classify_error(_500("boom")) == "unavailable"
