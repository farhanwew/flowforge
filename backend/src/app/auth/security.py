"""Pure crypto/token primitives — no DB, no FastAPI, zero native C wheels.

Password hashing uses PBKDF2-HMAC-SHA256 (100,000 iterations, 16-byte random
salt):
- Inside Cloudflare Workers (Pyodide), uses WebCrypto (`js.crypto.subtle`) so
  key derivation executes natively in BoringSSL/C++ in ~1ms of Worker CPU.
- Outside Workers (local pytest / CLI scripts), uses Python stdlib
  `hashlib.pbkdf2_hmac` with the exact same parameters and output format, so
  hashes are 100% portable between local tools and deployed Workers.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sys
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.config import get_settings
from app.models import Role

_PBKDF2_SCHEME = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 100_000
_PBKDF2_DKLEN = 32
_IS_PYODIDE = sys.platform == "emscripten"


def _pbkdf2_sync(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, _PBKDF2_DKLEN)


async def _pbkdf2_webcrypto(password: str, salt: bytes, iterations: int) -> bytes:
    from js import Object, Uint8Array, crypto  # noqa: PLC0415
    from pyodide.ffi import to_js  # noqa: PLC0415

    pw_bytes = password.encode("utf-8")
    key_material = await crypto.subtle.importKey(
        "raw",
        Uint8Array.new(pw_bytes),
        "PBKDF2",
        False,
        to_js(["deriveBits"]),
    )
    params = to_js(
        {
            "name": "PBKDF2",
            "salt": Uint8Array.new(salt),
            "iterations": iterations,
            "hash": "SHA-256",
        },
        dict_converter=Object.fromEntries,
    )
    bits = await crypto.subtle.deriveBits(params, key_material, _PBKDF2_DKLEN * 8)
    return Uint8Array.new(bits).to_bytes()


def hash_password_sync(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = _pbkdf2_sync(password, salt, _PBKDF2_ITERATIONS)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"{_PBKDF2_SCHEME}${_PBKDF2_ITERATIONS}${salt_b64}${dk_b64}"


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    if _IS_PYODIDE:
        dk = await _pbkdf2_webcrypto(password, salt, _PBKDF2_ITERATIONS)
    else:
        dk = _pbkdf2_sync(password, salt, _PBKDF2_ITERATIONS)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"{_PBKDF2_SCHEME}${_PBKDF2_ITERATIONS}${salt_b64}${dk_b64}"


async def verify_password(password: str, password_hash: str) -> bool:
    try:
        scheme, iter_s, salt_b64, expected_b64 = password_hash.split("$", 3)
        if scheme != _PBKDF2_SCHEME:
            return False
        iterations = int(iter_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(expected_b64)
    except (ValueError, TypeError):
        return False

    if _IS_PYODIDE:
        actual = await _pbkdf2_webcrypto(password, salt, iterations)
    else:
        actual = _pbkdf2_sync(password, salt, iterations)
    return hmac.compare_digest(actual, expected)


class TokenError(Exception):
    """Raised for any invalid/expired/tampered token — the caller maps this
    to a 401, never leaking which specific check failed."""


def _require_jwt_secret() -> str:
    secret = get_settings().jwt_secret_key
    if not secret:
        raise RuntimeError("JWT_SECRET_KEY is not configured")
    return secret


def create_access_token(*, user_id: uuid.UUID, tenant_id: uuid.UUID, role: Role) -> str:
    cfg = get_settings()
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(minutes=cfg.access_token_expire_minutes),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, _require_jwt_secret(), algorithm=cfg.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verifies signature + expiry. Raises TokenError on anything wrong —
    expired, tampered payload (signature won't verify), wrong algorithm,
    missing claims."""
    cfg = get_settings()
    try:
        claims = jwt.decode(token, _require_jwt_secret(), algorithms=[cfg.jwt_algorithm])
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
    """SHA-256 of the high-entropy refresh token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
