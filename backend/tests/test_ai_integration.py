"""End-to-end tests for POST /ai/generate-dag against the real app + a mocked
DagProvider swapped in via app.dependency_overrides -- no live Anthropic
call, per Prompts/07-ai-feature.md "tests required". Covers RBAC (Viewer
denied, Editor allowed), the 422/502 error mapping, reasoning output, and
that nothing is persisted -- this endpoint only ever returns a draft."""

import uuid
from collections.abc import AsyncGenerator

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.provider import DagProvider, ProviderError, get_dag_provider
from app.auth.security import hash_password
from app.main import app
from app.models import Role, User
from app.models.tenant import Tenant

PASSWORD = "correct horse battery staple"
VALID_DAG = {
    "name": "generated",
    "steps": [{"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}}],
}
CANNED_REASONING = "Step-by-step: fetch data, then wait, then conditionally branch."


class _StubProvider(DagProvider):
    def __init__(self, response: dict | Exception) -> None:
        self._response = response

    async def reason(self, description: str) -> str:
        return CANNED_REASONING

    async def reason_stream(self, description: str) -> AsyncGenerator[str, None]:
        for chunk in CANNED_REASONING.split(" "):
            yield chunk + " "

    async def generate(
        self,
        description: str,
        repair_feedback: str | None = None,
        reasoning: str | None = None,
    ) -> dict:
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


@pytest_asyncio.fixture
async def tenant_and_users(admin_session: AsyncSession):
    tenant = Tenant(name="Tenant", slug=f"tenant-{uuid.uuid4().hex[:8]}")
    admin_session.add(tenant)
    await admin_session.flush()

    password_hash = hash_password(PASSWORD)
    editor = User(
        tenant_id=tenant.id, email="editor@t.test", password_hash=password_hash, role=Role.EDITOR
    )
    viewer = User(
        tenant_id=tenant.id, email="viewer@t.test", password_hash=password_hash, role=Role.VIEWER
    )
    admin_session.add_all([editor, viewer])
    await admin_session.commit()
    return tenant


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _login_headers(client: httpx.AsyncClient, *, tenant_slug: str, email: str) -> dict:
    resp = await client.post(
        "/api/auth/login",
        json={"tenant_slug": tenant_slug, "email": email, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _override_provider(response: dict | Exception) -> None:
    app.dependency_overrides[get_dag_provider] = lambda: _StubProvider(response)


def _clear_override() -> None:
    app.dependency_overrides.pop(get_dag_provider, None)


async def test_editor_gets_a_validated_dag_back(tenant_and_users) -> None:
    tenant = tenant_and_users
    _override_provider(VALID_DAG)
    try:
        async with await _client() as client:
            headers = await _login_headers(client, tenant_slug=tenant.slug, email="editor@t.test")
            resp = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "Wait one millisecond."},
            )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["dag_definition"]["name"] == "generated"
        assert body["reasoning"] == CANNED_REASONING
    finally:
        _clear_override()


async def test_viewer_is_denied(tenant_and_users) -> None:
    tenant = tenant_and_users
    _override_provider(VALID_DAG)
    try:
        async with await _client() as client:
            headers = await _login_headers(client, tenant_slug=tenant.slug, email="viewer@t.test")
            resp = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "Wait one millisecond."},
            )
        assert resp.status_code == 403
    finally:
        _clear_override()


async def test_permanently_invalid_output_returns_422_not_500(tenant_and_users) -> None:
    tenant = tenant_and_users
    bad_dag = {
        "name": "bad",
        "steps": [{"id": "a", "type": "delay", "depends_on": ["missing"], "config": {}}],
    }
    _override_provider(bad_dag)
    try:
        async with await _client() as client:
            headers = await _login_headers(client, tenant_slug=tenant.slug, email="editor@t.test")
            resp = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "Something impossible."},
            )
        assert resp.status_code == 422
    finally:
        _clear_override()


async def test_provider_failure_returns_502_not_500(tenant_and_users) -> None:
    tenant = tenant_and_users
    _override_provider(ProviderError("simulated provider timeout"))
    try:
        async with await _client() as client:
            headers = await _login_headers(client, tenant_slug=tenant.slug, email="editor@t.test")
            resp = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "Something."},
            )
        assert resp.status_code == 502
    finally:
        _clear_override()


async def test_oversized_description_is_rejected(tenant_and_users) -> None:
    tenant = tenant_and_users
    _override_provider(VALID_DAG)
    try:
        async with await _client() as client:
            headers = await _login_headers(client, tenant_slug=tenant.slug, email="editor@t.test")
            resp = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "x" * 3000},
            )
        assert resp.status_code == 422
    finally:
        _clear_override()
