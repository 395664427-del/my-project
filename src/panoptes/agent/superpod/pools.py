"""两类池、令牌桶与熔断。

- **感知池**：线程 + ffmpeg 子进程 + ONNX（ONNX 释放 GIL；解码在子进程）。默认 `min(8, cpu)`。
- **视觉池**：HTTP 调用，默认 4；受每租户令牌桶与网关熔断约束。
- **不引入 vLLM / 第二套模型接入**：批处理只是把同一网关的调用池化（`llm.client.map_concurrent`）。

退避带抖动，熔断后进入半开探测；恢复探测成功才重新放行——限流不是"失败即放弃"。
"""

from __future__ import annotations

import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

#: 宪法成本基线：每分钟视频 ≤40 次视觉调用、≤400K 输入 token。
DEFAULT_CALLS_PER_MIN = 40
DEFAULT_TOKENS_PER_MIN = 400_000


class TokenBucket:
    def __init__(self, rate_per_min: float, burst: int | None = None,
                 clock=time.monotonic) -> None:
        self.rate = max(1e-6, float(rate_per_min)) / 60.0
        self.capacity = float(max(1, burst if burst is not None else int(rate_per_min)))
        self.tokens = self.capacity
        self.updated = clock()
        self.clock = clock
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = self.clock()
        elapsed = max(0.0, now - self.updated)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.updated = now

    def try_take(self, amount: float = 1.0) -> bool:
        with self._lock:
            self._refill()
            if self.tokens >= amount:
                self.tokens -= amount
                return True
            return False

    def wait_s(self, amount: float = 1.0) -> float:
        with self._lock:
            self._refill()
            if self.tokens >= amount:
                return 0.0
            return round((amount - self.tokens) / self.rate, 6)

    def snapshot(self) -> dict:
        with self._lock:
            self._refill()
            return {"tokens": round(self.tokens, 3), "capacity": self.capacity}


class CircuitBreaker:
    """每网关一个熔断器：closed → open → half_open → closed。"""

    def __init__(self, *, failure_threshold: int = 3, cooldown_s: float = 30.0,
                 clock=time.monotonic) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_s = max(0.1, cooldown_s)
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None
        self.state = "closed"
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self.state == "closed":
                return True
            if self.state == "open":
                if self.clock() - (self.opened_at or 0.0) >= self.cooldown_s:
                    self.state = "half_open"
                    return True
                return False
            return True  # half_open：放一个探测

    def success(self) -> None:
        with self._lock:
            self.failures = 0
            self.state = "closed"
            self.opened_at = None

    def failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.state = "open"
                self.opened_at = self.clock()

    def snapshot(self) -> dict:
        with self._lock:
            return {"state": self.state, "failures": self.failures}


@dataclass
class RetryPolicy:
    attempts: int = 2
    base_delay_s: float = 0.05
    max_delay_s: float = 2.0
    jitter: float = 0.5


def classify_error(exc: BaseException) -> str:
    """异常 → 七态里的错误分类（不把未知错误说成"未检出"）。"""
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    text = f"{type(exc).__name__}: {exc}".lower()
    if status == 429 or "rate" in text and "limit" in text:
        return "rate_limited"
    if isinstance(exc, TimeoutError) or "timeout" in text or "timed out" in text:
        return "timeout"
    if "json" in text or "parse" in text or "decode" in text:
        return "parse_error"
    if status in (401, 403, 404) or "not found" in text or "missing" in text:
        return "unavailable"
    return "unavailable"


def jittered_delay(attempt: int, policy: RetryPolicy, rng: random.Random | None = None) -> float:
    rng = rng or random.Random()
    base = min(policy.max_delay_s, policy.base_delay_s * (2 ** max(0, attempt)))
    return round(base + rng.uniform(0.0, base * policy.jitter), 6)


def retry_call(fn, *, policy: RetryPolicy | None = None, breaker: CircuitBreaker | None = None,
               sleep=time.sleep, on_retry=None):
    """同步重试；限流/超时重试一次，`parse_error` 不重试（输出坏了重试也一样）。"""
    policy = policy or RetryPolicy()
    for attempt in range(max(1, policy.attempts)):
        if breaker is not None and not breaker.allow():
            raise RuntimeError("circuit_open")
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - 分类后决定是否重试
            kind = classify_error(exc)
            if breaker is not None:
                breaker.failure()
            if attempt + 1 >= policy.attempts or kind == "parse_error":
                raise
            delay = jittered_delay(attempt, policy)
            if on_retry is not None:
                on_retry(kind, delay, attempt + 1)
            sleep(delay)
            continue
        if breaker is not None:
            breaker.success()
        return result
    raise RuntimeError("retry_exhausted")


class Pools:
    """一次运行内的池；线程池按需创建、运行结束统一关闭。"""

    def __init__(self, *, perception_workers: int = 0, vision_workers: int = 4,
                 queue_limit: int = 0, calls_per_min: int = DEFAULT_CALLS_PER_MIN,
                 tokens_per_min: int = DEFAULT_TOKENS_PER_MIN) -> None:
        cpu = os.cpu_count() or 4
        self.perception_workers = max(1, int(perception_workers or min(8, cpu)))
        self.vision_workers = max(1, int(vision_workers))
        self.queue_limit = max(1, int(queue_limit or 2 * (self.perception_workers + self.vision_workers)))
        self.call_bucket = TokenBucket(calls_per_min)
        self.token_bucket = TokenBucket(tokens_per_min)
        self.breaker = CircuitBreaker()
        self._perception: ThreadPoolExecutor | None = None
        self._vision: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()

    def _executor(self, kind: str) -> ThreadPoolExecutor:
        with self._lock:
            if kind == "vision":
                if self._vision is None:
                    self._vision = ThreadPoolExecutor(max_workers=self.vision_workers,
                                                      thread_name_prefix="superpod-vision")
                return self._vision
            if self._perception is None:
                self._perception = ThreadPoolExecutor(max_workers=self.perception_workers,
                                                       thread_name_prefix="superpod-perception")
            return self._perception

    def submit(self, kind: str, fn, *args, **kwargs):
        return self._executor(kind).submit(fn, *args, **kwargs)

    def shutdown(self) -> None:
        for pool in (self._perception, self._vision):
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=False)

    def metrics(self) -> dict:
        return {
            "perception_workers": self.perception_workers,
            "vision_workers": self.vision_workers,
            "queue_limit": self.queue_limit,
            "call_bucket": self.call_bucket.snapshot(),
            "token_bucket": self.token_bucket.snapshot(),
            "circuit": self.breaker.snapshot(),
        }
