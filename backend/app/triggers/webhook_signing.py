"""HMAC-SHA256 webhook signing/verification — pure, no DB, no FastAPI.

Signs `f"{timestamp}."` + the raw body (Stripe's construction), NOT the body
alone: if only the body were signed, an attacker could replay a captured
body with a fresh `X-FlowForge-Timestamp` and the signature would still
match (the body didn't change), making the replay-window check meaningless.
Binding the timestamp into the signed payload means the timestamp can't be
swapped without invalidating the signature."""

import hashlib
import hmac
from datetime import UTC, datetime

DEFAULT_REPLAY_WINDOW_SECONDS = 300


def sign(secret: str, timestamp: str, raw_body: bytes) -> str:
    payload = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def verify(
    secret: str,
    timestamp: str,
    raw_body: bytes,
    signature: str,
    *,
    now: datetime | None = None,
    window_seconds: int = DEFAULT_REPLAY_WINDOW_SECONDS,
) -> bool:
    try:
        ts = int(timestamp)
    except ValueError:
        return False

    current = (now or datetime.now(UTC)).timestamp()
    if abs(current - ts) > window_seconds:
        return False

    expected = sign(secret, timestamp, raw_body)
    # Constant-time: a variable-time compare would leak how many leading
    # bytes matched via response-time differences, letting an attacker
    # forge a valid signature byte-by-byte.
    return hmac.compare_digest(expected, signature)


def verify_github_signature(secret: str, raw_body: bytes, header: str) -> bool:
    """GitHub sends `sha256=<hex>` in the X-Hub-Signature-256 header.
    Signs just the raw body (no timestamp prefix), unlike FlowForge's
    custom format which binds the timestamp into the signed payload."""
    if not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, header)
