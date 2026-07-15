"""Token bucket, keyed per (tenant_id, user_id) — a FastAPI dependency
downstream of get_current_principal, not raw ASGI middleware, since it needs
the authenticated principal to key the bucket. In-memory, single-instance
MVP. # TODO: shared store (Redis) once the API runs as more than one
replica — the current dict is per-process and won't coordinate across them."""

import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status

from app.auth.dependencies import Principal, get_current_principal
from app.config import settings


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
        """Returns (allowed, retry_after_seconds). No `await` between the
        read and the write below, so this is atomic under asyncio's
        single-threaded event loop despite being unlocked."""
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


_default_limiter = TokenBucketLimiter(
    capacity=settings.rate_limit_capacity,
    refill_per_second=settings.rate_limit_refill_per_second,
)


def get_rate_limiter() -> TokenBucketLimiter:
    """Its own dependency (rather than a module-level constant referenced
    directly) so tests can swap in a tiny-capacity limiter via
    `app.dependency_overrides` and trip 429 deterministically without
    hammering the real endpoint hundreds of times."""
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
