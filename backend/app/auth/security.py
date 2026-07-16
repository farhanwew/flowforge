"""Pure crypto/token primitives — no DB, no FastAPI. Password hashing (argon2),
JWT access-token encode/verify, and opaque refresh-token generation/hashing."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.config import settings
from app.models import Role

# argon2, not bcrypt: passlib + bcrypt>=4.x raises `AttributeError: module
# 'bcrypt' has no attribute '__about__'` at runtime (a known passlib/bcrypt
# version mismatch). argon2 sidesteps the whole class of bug and is the
# stronger default anyway. See Prompts/03-api-auth.md.
_pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


def hash_password(password: str) -> str:
    return _pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _pwd_context.verify(password, password_hash)


class TokenError(Exception):
    """Raised for any invalid/expired/tampered token — the caller maps this
    to a 401, never leaking which specific check failed."""


def create_access_token(*, user_id: uuid.UUID, tenant_id: uuid.UUID, role: Role) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verifies signature + expiry. Raises TokenError on anything wrong —
    expired, tampered payload (signature won't verify), wrong algorithm,
    missing claims."""
    try:
        claims = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    for required in ("sub", "tenant_id", "role"):
        if required not in claims:
            raise TokenError(f"missing claim: {required}")
    return claims


def generate_refresh_token() -> str:
    """High-entropy opaque token — the token itself is the credential, never
    decoded, only looked up by its hash."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """SHA-256, not argon2: unlike passwords, this input is already
    high-entropy random (not guessable), so a slow KDF buys nothing and would
    just tax every refresh request. Hashing still means a leaked DB doesn't
    hand out live bearer tokens."""
    return hashlib.sha256(token.encode()).hexdigest()
