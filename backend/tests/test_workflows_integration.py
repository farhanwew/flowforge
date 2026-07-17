"""End-to-end workflow CRUD tests against the real FastAPI app + real
Postgres. Covers the three edge cases pinned in Prompts/04-workflow-crud.md:
cross-tenant access (-> 404, not 403), optimistic-concurrency lost update
(-> 409), and cursor stability under live inserts (no skip/duplicate)."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.main import app
from app.models import Role, Run, RunStatus, TriggerType, User
from app.models.tenant import Tenant
from app.workflows.rate_limit import TokenBucketLimiter, get_rate_limiter

PASSWORD = "correct horse battery staple"

VALID_DAG = {
    "name": "test-dag",
    "steps": [{"id": "a", "type": "delay", "config": {"duration_ms": 1}}],
}
VALID_DAG_V2 = {
    "name": "test-dag",
    "steps": [{"id": "a", "type": "delay", "config": {"duration_ms": 2}}],
}
INVALID_DAG = {
    "name": "bad",
    "steps": [{"id": "a", "type": "delay", "config": {}}],  # missing duration_ms
}


@pytest_asyncio.fixture
async def tenants_and_users(admin_session: AsyncSession):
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
    admin_a = User(
        tenant_id=tenant_a.id, email="admin@a.test", password_hash=password_hash, role=Role.ADMIN
    )
    editor_b = User(
        tenant_id=tenant_b.id, email="editor@b.test", password_hash=password_hash, role=Role.EDITOR
    )
    admin_session.add_all([editor_a, viewer_a, admin_a, editor_b])
    await admin_session.commit()

    return {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "editor_a": editor_a,
        "viewer_a": viewer_a,
        "admin_a": admin_a,
        "editor_b": editor_b,
    }


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _login_headers(
    client: httpx.AsyncClient, *, tenant_slug: str, email: str
) -> dict[str, str]:
    resp = await client.post(
        "/api/auth/login",
        json={"tenant_slug": tenant_slug, "email": email, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_create_workflow_happy_path(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "My Workflow", "description": "desc", "dag_definition": VALID_DAG},
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "My Workflow"
    assert body["current_version_id"] is not None
    # Not asserting a specific starting value: creation does an INSERT then
    # an UPDATE (wiring current_version_id, since the version row needs
    # workflow_id to exist first) — version_id_col legitimately bumps on
    # that UPDATE. Callers only need to echo back whatever value they're
    # given, not assume it starts at 1.
    assert isinstance(body["lock_version"], int)


async def test_has_active_schedule_reflects_schedule_state(tenants_and_users) -> None:
    """Prompts/10-trigger-ux.md: has_active_schedule is derived (never
    persisted), separate from is_active -- pins that it flips true once a
    schedule exists and active, and back to false once paused. Also pins
    has_paused_schedule, added after a user report that pausing a schedule
    made the list-page badge silently fall back to "Manual only" -- as if
    the workflow never had a schedule at all, not "paused"."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Scheduled WF", "dag_definition": VALID_DAG},
        )
        assert create_resp.status_code == 201, create_resp.text
        workflow_id = create_resp.json()["id"]
        assert create_resp.json()["has_active_schedule"] is False
        assert create_resp.json()["has_paused_schedule"] is False

        schedule_resp = await client.post(
            f"/api/workflows/{workflow_id}/schedules",
            headers=headers,
            json={"cron_expr": "0 12 * * *"},
        )
        assert schedule_resp.status_code == 201, schedule_resp.text
        schedule_id = schedule_resp.json()["id"]

        get_resp = await client.get(f"/api/workflows/{workflow_id}", headers=headers)
        assert get_resp.json()["has_active_schedule"] is True
        assert get_resp.json()["has_paused_schedule"] is False

        list_resp = await client.get("/api/workflows", headers=headers)
        listed = next(w for w in list_resp.json()["items"] if w["id"] == workflow_id)
        assert listed["has_active_schedule"] is True
        assert listed["has_paused_schedule"] is False

        await client.patch(
            f"/api/schedules/{schedule_id}", headers=headers, json={"active": False}
        )
        get_after_pause = await client.get(f"/api/workflows/{workflow_id}", headers=headers)
        assert get_after_pause.json()["has_active_schedule"] is False
        assert get_after_pause.json()["has_paused_schedule"] is True

        list_after_pause = await client.get("/api/workflows", headers=headers)
    listed_after = next(w for w in list_after_pause.json()["items"] if w["id"] == workflow_id)
    assert listed_after["has_active_schedule"] is False
    assert listed_after["has_paused_schedule"] is True


async def test_viewer_cannot_create_workflow(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="viewer@a.test"
        )
        resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Nope", "dag_definition": VALID_DAG},
        )
    assert resp.status_code == 403


async def test_invalid_dag_rejected_with_422(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Bad", "dag_definition": INVALID_DAG},
        )
    assert resp.status_code == 422


async def test_cross_tenant_access_returns_404_not_403(tenants_and_users) -> None:
    """Edge case 1: a workflow id from another tenant is invisible under
    RLS, so the handler's normal not-found path fires — 404, never 403 (a
    403 would leak that the row exists somewhere)."""
    fx = tenants_and_users
    async with await _client() as client:
        headers_a = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers_a,
            json={"name": "Tenant A's workflow", "dag_definition": VALID_DAG},
        )
        workflow_id = create_resp.json()["id"]

        headers_b = await _login_headers(
            client, tenant_slug=fx["tenant_b"].slug, email="editor@b.test"
        )
        resp = await client.get(f"/api/workflows/{workflow_id}", headers=headers_b)
    assert resp.status_code == 404


async def test_patch_mints_new_version_only_on_dag_change(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "V", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()
        workflow_id = workflow["id"]

        # Metadata-only patch: no new version.
        meta_resp = await client.patch(
            f"/api/workflows/{workflow_id}",
            headers=headers,
            json={"expected_lock_version": workflow["lock_version"], "description": "updated"},
        )
        assert meta_resp.status_code == 200
        versions_after_meta = await client.get(
            f"/api/workflows/{workflow_id}/versions", headers=headers
        )
        assert len(versions_after_meta.json()["items"]) == 1

        # DAG-changing patch: mints version 2.
        dag_resp = await client.patch(
            f"/api/workflows/{workflow_id}",
            headers=headers,
            json={
                "expected_lock_version": meta_resp.json()["lock_version"],
                "dag_definition": VALID_DAG_V2,
            },
        )
        assert dag_resp.status_code == 200
        versions_after_dag = await client.get(
            f"/api/workflows/{workflow_id}/versions", headers=headers
        )
        assert len(versions_after_dag.json()["items"]) == 2


async def test_patch_key_reordered_dag_does_not_mint_new_version(tenants_and_users) -> None:
    fx = tenants_and_users
    reordered = {"steps": VALID_DAG["steps"], "name": VALID_DAG["name"]}
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "V", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()

        patch_resp = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={
                "expected_lock_version": workflow["lock_version"],
                "dag_definition": reordered,
            },
        )
        assert patch_resp.status_code == 200
        versions = await client.get(
            f"/api/workflows/{workflow['id']}/versions", headers=headers
        )
    assert len(versions.json()["items"]) == 1


async def test_patch_stale_lock_version_returns_409(tenants_and_users) -> None:
    """Edge case 2: two Editors PATCH the same workflow. The second PATCH,
    built against a lock_version that's no longer current, must 409 rather
    than silently clobbering the first Editor's change."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "V", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()
        stale_lock_version = workflow["lock_version"]

        first = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={"expected_lock_version": stale_lock_version, "name": "First edit"},
        )
        assert first.status_code == 200

        second = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={"expected_lock_version": stale_lock_version, "name": "Second edit (stale)"},
        )
    assert second.status_code == 409


async def test_delete_is_admin_only_and_soft_deletes(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        editor_headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=editor_headers,
            json={"name": "To delete", "dag_definition": VALID_DAG},
        )
        workflow_id = create_resp.json()["id"]

        editor_delete = await client.delete(
            f"/api/workflows/{workflow_id}", headers=editor_headers
        )
        assert editor_delete.status_code == 403

        admin_headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="admin@a.test"
        )
        admin_delete = await client.delete(
            f"/api/workflows/{workflow_id}", headers=admin_headers
        )
        assert admin_delete.status_code == 204

        get_after_delete = await client.get(
            f"/api/workflows/{workflow_id}", headers=editor_headers
        )
    assert get_after_delete.status_code == 404


async def test_rollback_repoints_current_without_minting_a_new_version(tenants_and_users) -> None:
    """Rollback moves current_version_id directly to the target version --
    it does NOT copy-forward a new version row. Changed after user feedback
    that "roll back to v1" should make v1 the current version again, not
    create a v3 that happens to match v1's content while leaving current
    pointed at that new row."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "V", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()

        patch_resp = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={
                "expected_lock_version": workflow["lock_version"],
                "dag_definition": VALID_DAG_V2,
            },
        )
        assert patch_resp.status_code == 200

        versions_before = (
            await client.get(f"/api/workflows/{workflow['id']}/versions", headers=headers)
        ).json()["items"]
        assert len(versions_before) == 2
        v1 = next(v for v in versions_before if v["version_number"] == 1)

        rollback_resp = await client.post(
            f"/api/workflows/{workflow['id']}/rollback",
            headers=headers,
            json={"target_version": 1},
        )
        assert rollback_resp.status_code == 200
        # current_version_id points directly at v1's own row -- no new
        # version was minted to hold a copy of its content.
        assert rollback_resp.json()["current_version_id"] == v1["id"]

        versions_after_resp = await client.get(
            f"/api/workflows/{workflow['id']}/versions", headers=headers
        )
        get_resp = await client.get(f"/api/workflows/{workflow['id']}", headers=headers)
    versions_after = versions_after_resp.json()["items"]
    assert len(versions_after) == 2  # still just v1 and v2 -- no v3
    assert get_resp.json()["current_version_id"] == v1["id"]

    # Rolling back again to the version that's already current is a
    # trivial no-op -- still no new version, pointer unchanged.
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        repeat_resp = await client.post(
            f"/api/workflows/{workflow['id']}/rollback",
            headers=headers,
            json={"target_version": 1},
        )
        assert repeat_resp.status_code == 200
        assert repeat_resp.json()["current_version_id"] == v1["id"]
        versions_final = (
            await client.get(f"/api/workflows/{workflow['id']}/versions", headers=headers)
        ).json()["items"]
    assert len(versions_final) == 2


async def test_workflow_list_pagination_no_skip_or_duplicate(tenants_and_users) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        created_ids = set()
        for i in range(5):
            resp = await client.post(
                "/api/workflows",
                headers=headers,
                json={"name": f"WF {i}", "dag_definition": VALID_DAG},
            )
            created_ids.add(resp.json()["id"])

        seen_ids: set[str] = set()
        cursor = None
        pages = 0
        while True:
            params = {"limit": 2}
            if cursor:
                params["cursor"] = cursor
            page_resp = await client.get("/api/workflows", headers=headers, params=params)
            page = page_resp.json()
            for item in page["items"]:
                assert item["id"] not in seen_ids, "duplicate row across pages"
                seen_ids.add(item["id"])
            pages += 1
            cursor = page["next_cursor"]
            if cursor is None:
                break
            assert pages < 20, "pagination did not terminate"
    assert created_ids <= seen_ids


async def test_runs_cursor_stable_under_concurrent_insert(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """Edge case 3: a new run arrives between page 1 and page 2 of run
    history. The keyset cursor must not skip or duplicate the runs already
    paged through, and the new run (newer than the cursor) must not leak
    into a page that was fetched before it existed."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Has runs", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()

    workflow_id = uuid.UUID(workflow["id"])
    version_id = uuid.UUID(workflow["current_version_id"])
    base_time = datetime.now(UTC) - timedelta(hours=1)
    run_ids = []
    for i in range(4):
        run = Run(
            tenant_id=fx["tenant_a"].id,
            workflow_id=workflow_id,
            workflow_version_id=version_id,
            status=RunStatus.SUCCEEDED,
            trigger_type=TriggerType.MANUAL,
            created_at=base_time + timedelta(seconds=i),
        )
        admin_session.add(run)
        await admin_session.flush()
        run_ids.append(str(run.id))
    await admin_session.commit()

    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        page1_resp = await client.get(
            f"/api/workflows/{workflow_id}/runs", headers=headers, params={"limit": 2}
        )
        page1 = page1_resp.json()
        assert len(page1["items"]) == 2

        # A brand-new run arrives — newer than everything paged so far — in
        # between fetching page 1 and page 2.
        new_run = Run(
            tenant_id=fx["tenant_a"].id,
            workflow_id=workflow_id,
            workflow_version_id=version_id,
            status=RunStatus.SUCCEEDED,
            trigger_type=TriggerType.MANUAL,
            created_at=datetime.now(UTC),
        )
        admin_session.add(new_run)
        await admin_session.commit()

        page2_resp = await client.get(
            f"/api/workflows/{workflow_id}/runs",
            headers=headers,
            params={"limit": 2, "cursor": page1["next_cursor"]},
        )
        page2 = page2_resp.json()

    page1_ids = {item["id"] for item in page1["items"]}
    page2_ids = {item["id"] for item in page2["items"]}
    assert page1_ids.isdisjoint(page2_ids)
    assert str(new_run.id) not in page2_ids
    assert page1_ids | page2_ids == set(run_ids)


async def test_rate_limit_returns_429_with_retry_after(tenants_and_users) -> None:
    fx = tenants_and_users
    # Must be the SAME instance across requests — a lambda that constructs a
    # fresh TokenBucketLimiter per call would hand every request a full
    # bucket, never tripping the limit.
    test_limiter = TokenBucketLimiter(capacity=1, refill_per_second=0.0001)
    app.dependency_overrides[get_rate_limiter] = lambda: test_limiter
    try:
        async with await _client() as client:
            headers = await _login_headers(
                client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
            )
            first = await client.get("/api/workflows", headers=headers)
            assert first.status_code == 200
            second = await client.get("/api/workflows", headers=headers)
        assert second.status_code == 429
        assert "Retry-After" in second.headers
    finally:
        del app.dependency_overrides[get_rate_limiter]


async def test_patch_is_active_toggles_the_enqueue_gate(tenants_and_users) -> None:
    """Prompts/10-trigger-ux.md: is_active was exposed on WorkflowOut for
    reads since branch 08 but had no write path at all -- the list badge
    always read "Active" because nothing could ever set it otherwise."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Toggle WF", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()
        assert workflow["is_active"] is True

        patch_resp = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={"expected_lock_version": workflow["lock_version"], "is_active": False},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["is_active"] is False

        # A deactivated workflow can no longer be triggered -- same 409 the
        # existing is_active enqueue-gate check already produces.
        trigger_resp = await client.post(
            f"/api/workflows/{workflow['id']}/runs", headers=headers
        )
    assert trigger_resp.status_code == 409


async def test_delete_version_guards(tenants_and_users, admin_session: AsyncSession) -> None:
    """A version can only be deleted if it's (a) not the current version
    and (b) never referenced by any Run -- both enforced with a clear 409,
    not a raw DB integrity error."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Delete Version WF", "dag_definition": VALID_DAG},
        )
        workflow = create_resp.json()

        # Can't delete the current (only) version.
        delete_current_resp = await client.delete(
            f"/api/workflows/{workflow['id']}/versions/1", headers=headers
        )
        assert delete_current_resp.status_code == 409

        # Edit to mint v2 (now current); v1 is no longer current but has no
        # runs yet -- should be deletable.
        patch_resp = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={
                "expected_lock_version": workflow["lock_version"],
                "dag_definition": VALID_DAG_V2,
            },
        )
        assert patch_resp.status_code == 200

        v1_id = (
            await client.get(f"/api/workflows/{workflow['id']}/versions", headers=headers)
        ).json()["items"]
        v1_id = next(v["id"] for v in v1_id if v["version_number"] == 1)

        # Point a Run at v1 directly (admin connection -- this test only
        # needs the row to exist, not a full worker execution).
        run = Run(
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            workflow_version_id=uuid.UUID(v1_id),
            status=RunStatus.SUCCEEDED,
            trigger_type=TriggerType.MANUAL,
        )
        admin_session.add(run)
        await admin_session.commit()

        used_resp = await client.delete(
            f"/api/workflows/{workflow['id']}/versions/1", headers=headers
        )
        assert used_resp.status_code == 409

        # Edit again to mint v3 -- v2 is no longer current, and nothing
        # references it (the run above points at v1), so it's now the one
        # actually deletable version in this test.
        patch2_resp = await client.patch(
            f"/api/workflows/{workflow['id']}",
            headers=headers,
            json={
                "expected_lock_version": patch_resp.json()["lock_version"],
                "dag_definition": VALID_DAG,
            },
        )
        assert patch2_resp.status_code == 200

        deletable_resp = await client.delete(
            f"/api/workflows/{workflow['id']}/versions/2", headers=headers
        )
        assert deletable_resp.status_code == 204

        versions_resp = await client.get(
            f"/api/workflows/{workflow['id']}/versions", headers=headers
        )
    remaining = {v["version_number"] for v in versions_resp.json()["items"]}
    assert remaining == {1, 3}
