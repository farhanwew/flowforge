"""Pure token-bucket tests — no DB, no FastAPI. time.monotonic() barely
advances between calls in a tight loop, so capacity exhaustion is
deterministic without any real sleeping."""

from app.workflows.rate_limit import TokenBucketLimiter


def test_allows_up_to_capacity_then_blocks() -> None:
    limiter = TokenBucketLimiter(capacity=3, refill_per_second=0.0001)
    key = ("tenant-a", "user-a")
    results = [limiter.check(key)[0] for _ in range(5)]
    assert results == [True, True, True, False, False]


def test_retry_after_is_positive_when_blocked() -> None:
    limiter = TokenBucketLimiter(capacity=1, refill_per_second=0.5)
    key = ("tenant-a", "user-a")
    assert limiter.check(key) == (True, 0.0)
    allowed, retry_after = limiter.check(key)
    assert not allowed
    assert retry_after > 0


def test_buckets_are_independent_per_key() -> None:
    limiter = TokenBucketLimiter(capacity=1, refill_per_second=0.0001)
    assert limiter.check(("tenant-a", "user-a"))[0] is True
    # A different tenant/user must not be affected by tenant-a's bucket.
    assert limiter.check(("tenant-b", "user-b"))[0] is True
