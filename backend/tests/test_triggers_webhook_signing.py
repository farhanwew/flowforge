"""Pure HMAC sign/verify tests — no DB. Covers edge case 2: replay and
forgery must both be rejected."""

from datetime import UTC, datetime, timedelta

from app.triggers.webhook_signing import sign, verify, verify_github_signature

SECRET = "test-webhook-secret"


def test_valid_signature_verifies() -> None:
    now = datetime.now(UTC)
    ts = str(int(now.timestamp()))
    body = b'{"event": "run.triggered"}'
    sig = sign(SECRET, ts, body)
    assert verify(SECRET, ts, body, sig, now=now)


def test_forged_body_rejected() -> None:
    """Tampered body with a signature computed for the original body."""
    now = datetime.now(UTC)
    ts = str(int(now.timestamp()))
    original_body = b'{"amount": 10}'
    sig = sign(SECRET, ts, original_body)
    tampered_body = b'{"amount": 999999}'
    assert not verify(SECRET, ts, tampered_body, sig, now=now)


def test_wrong_secret_rejected() -> None:
    now = datetime.now(UTC)
    ts = str(int(now.timestamp()))
    body = b"payload"
    sig = sign("a-different-secret", ts, body)
    assert not verify(SECRET, ts, body, sig, now=now)


def test_replayed_body_with_fresh_timestamp_rejected() -> None:
    """The core defense this signing scheme exists for: signing the body
    alone would let a captured (body, sig) pair be replayed with a fresh
    timestamp and still verify, since the body didn't change. Because the
    timestamp is INSIDE the signed payload, swapping it invalidates the
    signature."""
    now = datetime.now(UTC)
    original_ts = str(int((now - timedelta(minutes=10)).timestamp()))
    body = b'{"event": "run.triggered"}'
    original_sig = sign(SECRET, original_ts, body)

    replayed_ts = str(int(now.timestamp()))
    # Attacker keeps the original signature but swaps in a fresh timestamp
    # to slide through the replay window.
    assert not verify(SECRET, replayed_ts, body, original_sig, now=now)


def test_stale_timestamp_outside_window_rejected() -> None:
    now = datetime.now(UTC)
    old_ts = str(int((now - timedelta(minutes=10)).timestamp()))
    body = b"payload"
    sig = sign(SECRET, old_ts, body)
    assert not verify(SECRET, old_ts, body, sig, now=now, window_seconds=300)


def test_timestamp_within_window_accepted() -> None:
    now = datetime.now(UTC)
    recent_ts = str(int((now - timedelta(minutes=2)).timestamp()))
    body = b"payload"
    sig = sign(SECRET, recent_ts, body)
    assert verify(SECRET, recent_ts, body, sig, now=now, window_seconds=300)


def test_non_numeric_timestamp_rejected() -> None:
    body = b"payload"
    sig = sign(SECRET, "not-a-number", body)
    assert not verify(SECRET, "not-a-number", body, sig)


def test_github_valid_signature_verifies() -> None:
    import hashlib
    import hmac

    body = b'{"zen": "avoid administrative distraction"}'
    expected = "sha256=" + hmac.new(
        SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    assert verify_github_signature(SECRET, body, expected)


def test_github_wrong_secret_rejected() -> None:
    import hashlib
    import hmac

    body = b"payload"
    wrong = "sha256=" + hmac.new(
        b"wrong-secret", body, hashlib.sha256
    ).hexdigest()
    assert not verify_github_signature(SECRET, body, wrong)


def test_github_tampered_body_rejected() -> None:
    import hashlib
    import hmac

    original = b'{"event": "push"}'
    sig = "sha256=" + hmac.new(SECRET.encode(), original, hashlib.sha256).hexdigest()
    tampered = b'{"event": "delete"}'
    assert not verify_github_signature(SECRET, tampered, sig)


def test_github_missing_prefix_rejected() -> None:
    assert not verify_github_signature(SECRET, b"body", "not-sha256=")
