"""End-to-end auth tests against the real FastAPI app + real Postgres
(the admin_session/app_engine fixtures from conftest.py). Covers the happy
path plus the three edge cases pinned in Prompts/03-api-auth.md: tenant
spoofing, bad/tampered tokens, and privilege escalation."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password, hash_refresh_token
from app.main import app
from app.models import RefreshToken, Role, User
from app.models.tenant import Tenant

PASSWORD = "correct horse battery staple"


@pytest_asyncio.fixture
async def two_tenants_with_login_users(admin_session: AsyncSession):
    """Two tenants, each with a real (loginable) Editor user, plus a Viewer
    in tenant A for the privilege-escalation test."""
    tenant_a = Tenant(name="Tenant A", slug=f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(name="Tenant B", slug=f"tenant-b-{uuid.uuid4().hex[:8]}")
    admin_session.add_all([tenant_a, tenant_b])
    await admin_session.flush()

    password_hash = hash_password(PASSWORD)
    editor_a = User(
        tenant_id=tenant_a.id, email="editor@a.test", password_hash=password_hash, role=Role.EDITOR
    )
    viewer_a = User(
        tenant_id=tenant_a.id, email="viewer@a.test", password_hash=password_hash, role=Role.VIEWER
    )
    editor_b = User(
        tenant_id=tenant_b.id, email="editor@b.test", password_hash=password_hash, role=Role.EDITOR
    )
    admin_session.add_all([editor_a, viewer_a, editor_b])
    await admin_session.commit()

    return {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "editor_a": editor_a,
        "viewer_a": viewer_a,
        "editor_b": editor_b,
    }


async def _client():
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _login(client: httpx.AsyncClient, *, tenant_slug: str, email: str, password: str):
    return await client.post(
        "/api/auth/login",
        json={"tenant_slug": tenant_slug, "email": email, "password": password},
    )


async def test_login_happy_path(two_tenants_with_login_users) -> None:
    fx = two_tenants_with_login_users
    async with await _client() as client:
        resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["token_type"] == "bearer"
    # refresh_token no longer travels in the JSON body -- only via
    # Set-Cookie (HttpOnly, so it's not readable from JS either).
    assert "refresh_token" not in body
    assert resp.cookies.get("refresh_token")
    set_cookie_header = resp.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie_header
    assert "samesite=strict" in set_cookie_header


async def test_login_wrong_password_rejected(two_tenants_with_login_users) -> None:
    fx = two_tenants_with_login_users
    async with await _client() as client:
        resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password="wrong"
        )
    assert resp.status_code == 401


async def test_login_wrong_tenant_slug_rejected(two_tenants_with_login_users) -> None:
    """editor@a.test is a real email/password, but under tenant B's slug it
    doesn't exist — proves login can't be fooled by a correct email+password
    paired with the wrong tenant."""
    fx = two_tenants_with_login_users
    async with await _client() as client:
        resp = await _login(
            client, tenant_slug=fx["tenant_b"].slug, email="editor@a.test", password=PASSWORD
        )
    assert resp.status_code == 401


async def test_refresh_rotates_token_and_grace_period_tolerates_replay(
    two_tenants_with_login_users, admin_session: AsyncSession
) -> None:
    """Rotation still mints a fresh token pair per call, but a replay of the
    just-rotated-out token within _REFRESH_GRACE_PERIOD now succeeds instead
    of hard-failing -- covers the legitimate race where a client's own page
    reload destroys the JS context before it can persist the newly-issued
    token (see Prompts entry on the auth-context race). A replay *after*
    the grace period has elapsed still correctly fails."""
    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
        # Read the value straight off this response's Set-Cookie -- avoids
        # ever touching the client-level jar, which raises CookieConflict
        # once a cookie with the same name but a different recorded
        # domain/path (e.g. from a manually-overridden request) exists
        # alongside the server's actual one. Every subsequent call in this
        # test passes its target token explicitly via a raw Cookie header
        # instead of relying on the jar at all, so there's exactly one
        # unambiguous way to know which token each request used.
        old_refresh = login_resp.cookies.get("refresh_token")
        assert old_refresh

        first = await client.post(
            "/api/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}
        )
        assert first.status_code == 200
        new_refresh = first.cookies.get("refresh_token")
        assert new_refresh != old_refresh

        # Immediate replay of the rotated-out token: within the grace
        # period, so it succeeds and mints yet another fresh pair.
        replay = await client.post(
            "/api/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}
        )
        assert replay.status_code == 200
        replay_refresh = replay.cookies.get("refresh_token")
        assert replay_refresh not in (old_refresh, new_refresh)

        # The token from the very first rotation still works too.
        second = await client.post(
            "/api/auth/refresh", headers={"Cookie": f"refresh_token={new_refresh}"}
        )
        assert second.status_code == 200

        # Backdate old_refresh's revocation past the grace period (directly
        # in the DB -- sleeping past a 10s window in a test isn't worth the
        # real time cost) and confirm a late replay is rejected.
        row = await admin_session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(old_refresh))
        )
        row.revoked_at = datetime.now(UTC) - timedelta(seconds=30)
        await admin_session.commit()

        late_replay = await client.post(
            "/api/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}
        )
        assert late_replay.status_code == 401


async def test_logout_revokes_refresh_token(two_tenants_with_login_users) -> None:
    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
        refresh_token = login_resp.cookies.get("refresh_token")
        assert refresh_token

        logout_resp = await client.post(
            "/api/auth/logout", headers={"Cookie": f"refresh_token={refresh_token}"}
        )
        assert logout_resp.status_code == 204
        # The cookie must actually be cleared client-side too -- an expired
        # Max-Age=0 Set-Cookie, not just a server-side revoke.
        assert "max-age=0" in logout_resp.headers.get("set-cookie", "").lower()

        reuse = await client.post(
            "/api/auth/refresh", headers={"Cookie": f"refresh_token={refresh_token}"}
        )
        assert reuse.status_code == 401


async def test_expired_or_malformed_bearer_token_rejected() -> None:
    async with await _client() as client:
        resp = await client.get(
            "/api/auth/me", headers={"Authorization": "Bearer not-a-real-jwt"}
        )
    assert resp.status_code == 401


async def test_missing_bearer_token_rejected() -> None:
    async with await _client() as client:
        resp = await client.get("/api/auth/me")
    assert resp.status_code in (401, 403)  # HTTPBearer with no header -> 403 by default


async def test_tenant_spoofing_via_body_does_not_change_scope(
    two_tenants_with_login_users,
) -> None:
    """The /auth/me response reflects the token's tenant_id, never anything
    the caller could put in a request body — there's no tenant_id field to
    even send here, which is itself the guarantee this test pins."""
    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
        access_token = login_resp.json()["access_token"]

        me_resp = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {access_token}"}
        )
    assert me_resp.status_code == 200
    assert me_resp.json()["tenant_id"] == str(fx["tenant_a"].id)
    assert me_resp.json()["tenant_id"] != str(fx["tenant_b"].id)


async def test_privilege_escalation_blocked_server_side(two_tenants_with_login_users) -> None:
    """A Viewer's token must be rejected by a write-permission-gated route
    even though nothing in the request itself signals intent — this is
    enforced by RBAC middleware, not by trusting the client."""
    from fastapi import APIRouter, Depends

    from app.auth.dependencies import require
    from app.auth.permissions import Permission

    # A minimal route mounted only for this test, gated the same way any real
    # write endpoint (branch 04+) will be — proves the require() dependency
    # itself 403s a Viewer, independent of any specific business route.
    probe_router = APIRouter()

    @probe_router.post("/_test/write-probe")
    async def write_probe(_: object = Depends(require(Permission.WORKFLOW_WRITE))) -> dict:
        return {"ok": True}

    app.include_router(probe_router, prefix="/api")

    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="viewer@a.test", password=PASSWORD
        )
        access_token = login_resp.json()["access_token"]

        resp = await client.post(
            "/api/_test/write-probe", headers={"Authorization": f"Bearer {access_token}"}
        )
    assert resp.status_code == 403


async def test_malformed_login_payload_rejected_with_422() -> None:
    async with await _client() as client:
        resp = await client.post("/api/auth/login", json={"email": "not-an-email"})
    assert resp.status_code == 422


async def test_oversized_login_payload_rejected_with_422() -> None:
    async with await _client() as client:
        resp = await client.post(
            "/api/auth/login",
            json={
                "tenant_slug": "a" * 5000,
                "email": "a@b.com",
                "password": "x",
            },
        )
    assert resp.status_code == 422
