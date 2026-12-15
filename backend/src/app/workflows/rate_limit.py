"""Token bucket rate limiter, keyed per (tenant_id, user_id).
In-memory per-isolate limiter; for strict global limits across edge PoPs,
Cloudflare Rate Limiting rules or a Durable Object can be placed in front."""

import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status

from app.auth.dependencies import Principal, get_current_principal
from app.config import get_settings


@dataclass
class _Bucket:
    tokens: float
    last_refill: float


class TokenBucketLimiter:
    def __init__(self, capacity: int, refill_per_second: float) -> None:
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self._buckets: dict[tuple, _Bucket] = {}

    def check(self, key: tuple) -> tuple[bool, float]:
        now = time.monotonic()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _Bucket(tokens=float(self.capacity), last_refill=now)
            self._buckets[key] = bucket
        elapsed = now - bucket.last_refill
        bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_per_second)
        bucket.last_refill = now
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return True, 0.0
        retry_after = (1 - bucket.tokens) / self.refill_per_second
        return False, retry_after


_default_limiter: TokenBucketLimiter | None = None


def get_rate_limiter() -> TokenBucketLimiter:
    global _default_limiter
    if _default_limiter is None:
        cfg = get_settings()
        _default_limiter = TokenBucketLimiter(
            capacity=cfg.rate_limit_capacity,
            refill_per_second=cfg.rate_limit_refill_per_second,
        )
    return _default_limiter


def rate_limit(
    principal: Principal = Depends(get_current_principal),
    limiter: TokenBucketLimiter = Depends(get_rate_limiter),
) -> None:
    allowed, retry_after = limiter.check((principal.tenant_id, principal.user_id))
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="rate limit exceeded",
            headers={"Retry-After": str(max(1, int(retry_after) + 1))},
        )
