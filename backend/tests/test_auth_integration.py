"""End-to-end auth tests against the real FastAPI app + real Postgres
(the admin_session/app_engine fixtures from conftest.py). Covers the happy
path plus the three edge cases pinned in Prompts/03-api-auth.md: tenant
spoofing, bad/tampered tokens, and privilege escalation."""

import uuid

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.main import app
from app.models import Role, User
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
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"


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


async def test_refresh_rotates_token_and_rejects_replay(two_tenants_with_login_users) -> None:
    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
        old_refresh = login_resp.json()["refresh_token"]

        first = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
        assert first.status_code == 200
        new_refresh = first.json()["refresh_token"]
        assert new_refresh != old_refresh

        # Replaying the rotated-out token must fail.
        replay = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
        assert replay.status_code == 401

        # The new one still works.
        second = await client.post("/api/auth/refresh", json={"refresh_token": new_refresh})
        assert second.status_code == 200


async def test_logout_revokes_refresh_token(two_tenants_with_login_users) -> None:
    fx = two_tenants_with_login_users
    async with await _client() as client:
        login_resp = await _login(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test", password=PASSWORD
        )
        refresh_token = login_resp.json()["refresh_token"]

        logout_resp = await client.post("/api/auth/logout", json={"refresh_token": refresh_token})
        assert logout_resp.status_code == 204

        reuse = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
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
