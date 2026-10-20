"""限流器：无 Redis 时内存桶必须可用；Redis 不可达时诚实退回内存。"""

from __future__ import annotations

from panoptes.platform.app import RateLimiter


def test_memory_bucket_limits_burst():
    limiter = RateLimiter(per_minute=60, burst=2)
    assert limiter.backend == "memory"
    assert limiter.check("k", per_minute=60, burst=2)[0] is True
    assert limiter.check("k", per_minute=60, burst=2)[0] is True
    allowed, retry = limiter.check("k", per_minute=60, burst=2)
    assert allowed is False
    assert retry >= 1


def test_unreachable_redis_falls_back_to_memory():
    limiter = RateLimiter(per_minute=60, burst=1, redis_url="redis://127.0.0.1:1/0")
    assert limiter.backend in ("memory-fallback", "memory")
    assert limiter.check("fallback", per_minute=60, burst=1)[0] is True
