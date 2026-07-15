"""Pure crypto/token tests — no DB, no FastAPI. Proves password hashing and
JWT verification behave correctly, including the "tampered claim" and
"expired token" edge cases from Prompts/03-api-auth.md."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.auth.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.config import settings
from app.models import Role


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", hashed)
    assert not verify_password("wrong password", hashed)


def test_password_hash_is_not_plaintext() -> None:
    assert hash_password("secret") != "secret"


def test_access_token_roundtrip() -> None:
    user_id, tenant_id = uuid.uuid4(), uuid.uuid4()
    token = create_access_token(user_id=user_id, tenant_id=tenant_id, role=Role.EDITOR)
    claims = decode_access_token(token)
    assert claims["sub"] == str(user_id)
    assert claims["tenant_id"] == str(tenant_id)
    assert claims["role"] == "editor"


def test_expired_token_rejected() -> None:
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "role": "viewer",
        "iat": now - timedelta(minutes=30),
        "exp": now - timedelta(minutes=15),
    }
    expired = jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(TokenError):
        decode_access_token(expired)


def test_tampered_role_claim_rejected() -> None:
    """A token re-signed with the wrong secret (simulating an attacker who
    edited a claim and re-signed) must fail signature verification."""
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "role": "admin",  # attacker-elevated role
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    tampered = jwt.encode(
        claims, "wrong-secret-attacker-doesnt-know-the-real-one", algorithm="HS256"
    )
    with pytest.raises(TokenError):
        decode_access_token(tampered)


def test_token_signed_with_none_algorithm_rejected() -> None:
    """The classic `alg: none` JWT bypass — decode_access_token pins the
    algorithm allowlist, so this must never validate."""
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "role": "admin",
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    forged = jwt.encode(claims, "", algorithm="none")
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_refresh_token_hash_is_deterministic_and_one_way() -> None:
    token = generate_refresh_token()
    assert hash_refresh_token(token) == hash_refresh_token(token)
    assert hash_refresh_token(token) != token


def test_refresh_tokens_are_unique() -> None:
    tokens = {generate_refresh_token() for _ in range(100)}
    assert len(tokens) == 100
