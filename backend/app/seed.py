"""Seed script: one tenant, three users (one per role), three example workflows.

Deliberately runs through the app role (SessionLocal / tenant_scoped_session),
not the admin role — the same path production code uses. This exercises the
FORCE-RLS trap documented in Prompts/01-data-layer.md: `tenants` has no RLS
policy (it IS the isolation boundary, not a tenant-owned resource), so it can
be inserted into directly, but every other table requires `app.tenant_id` to
be SET LOCAL first or the RLS policy's WITH CHECK silently rejects the insert.

Run with: uv run python -m app.seed
"""

import asyncio

from sqlalchemy import select

from app.auth.security import hash_password
from app.db import SessionLocal, tenant_scoped_session
from app.models import Role, Schedule, User, Workflow, WorkflowVersion
from app.models.tenant import Tenant

# Real argon2 hash of a known dev password so the seeded users are actually
# usable for local login/E2E testing (feat/api-auth). Dev-only credential —
# never used outside local/demo environments.
SEED_PASSWORD = "flowforge-dev-password"  # noqa: S105 — dev-only seed credential
SEED_PASSWORD_HASH = hash_password(SEED_PASSWORD)

SAMPLE_DAG = {
    "name": "sample-workflow",
    "timeout_ms": 60000,
    "steps": [
        {
            "id": "fetch",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://httpbin.org/json"},
            "retry": {"max_attempts": 3, "backoff": "exponential", "initial_delay_ms": 1000},
            "timeout_ms": 10000,
        },
        {
            "id": "wait",
            "type": "delay",
            "depends_on": ["fetch"],
            "config": {"duration_ms": 2000},
        },
    ],
}

# Parallel HTTP fetches then merge with a script
PARALLEL_DAG = {
    "name": "parallel-fetch",
    "timeout_ms": 30000,
    "steps": [
        {
            "id": "fetch_users",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://jsonplaceholder.typicode.com/users"},
            "timeout_ms": 10000,
        },
        {
            "id": "fetch_posts",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://jsonplaceholder.typicode.com/posts"},
            "timeout_ms": 10000,
        },
        {
            "id": "count_results",
            "type": "script",
            "depends_on": ["fetch_users", "fetch_posts"],
            "config": {"expression": "1 + 1"},
        },
    ],
}

# Conditional branch: check response, take different path
CONDITIONAL_DAG = {
    "name": "conditional-example",
    "timeout_ms": 30000,
    "steps": [
        {
            "id": "check_api",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://httpbin.org/status/200"},
            "timeout_ms": 10000,
        },
        {
            "id": "is_success",
            "type": "conditional",
            "depends_on": ["check_api"],
            "config": {
                "expression": "True",
                "if_true": ["on_ok"],
                "if_false": ["on_fail"],
            },
        },
        {
            "id": "on_ok",
            "type": "http",
            "depends_on": ["is_success"],
            "config": {"method": "POST", "url": "https://httpbin.org/post", "body": {"ok": True}},
        },
        {
            "id": "on_fail",
            "type": "script",
            "depends_on": ["is_success"],
            "config": {"expression": '"API call failed"'},
        },
    ],
}

# Demo failure: step 1 calls a slow endpoint with a tight timeout (2s),
# the 10s delay endpoint wins — step 1 times out after 2s, retries once,
# fails. Step 2 (depends on step 1) gets skipped. Step 3 (independent)
# still succeeds. Overall run: FAILED.
FAILURE_DEMO_DAG = {
    "name": "failure-demo",
    "timeout_ms": 60000,
    "steps": [
        {
            "id": "risky_call",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://httpbin.org/delay/10"},
            "retry": {"max_attempts": 2, "backoff": "exponential", "initial_delay_ms": 500},
            "timeout_ms": 2000,
        },
        {
            "id": "process_data",
            "type": "script",
            "depends_on": ["risky_call"],
            "config": {"expression": "1 + 1"},
        },
        {
            "id": "cleanup",
            "type": "delay",
            "depends_on": [],
            "config": {"duration_ms": 500},
        },
    ],
}

# Scheduled heartbeat: runs every 5 minutes via cron, simple delay + script
CRON_DAG = {
    "name": "scheduled-heartbeat",
    "timeout_ms": 10000,
    "steps": [
        {
            "id": "ping",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://httpbin.org/get"},
            "timeout_ms": 15000,
        },
        {
            "id": "log",
            "type": "script",
            "depends_on": ["ping"],
            # simpleeval has no f-string support (not a real Python eval) -- string
            # concatenation is the sandboxed-evaluator-compatible way to build this.
            "config": {"expression": '"heartbeat ok at " + str(steps.ping.output.status_code)'},
        },
    ],
}

# Realistic conditional demo: fetch users from API, check status + body,
# branch based on conditions to show all 16 operators in action.
CONDITIONAL_OPERATORS_DAG = {
    "name": "conditional-operators-demo",
    "timeout_ms": 30000,
    "steps": [
        {
            "id": "fetch_users",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://jsonplaceholder.typicode.com/users"},
            "timeout_ms": 15000,
        },
        {
            "id": "count_users",
            "type": "script",
            "depends_on": ["fetch_users"],
            "config": {"expression": "len(steps[\"fetch_users\"][\"output\"][\"body\"])"},
        },
        {
            "id": "check_conditions",
            "type": "conditional",
            "depends_on": ["count_users"],
            # Checks: status_code == 200 AND count > 0 AND body is not empty
            "config": {
                "expression": (
                    "(steps.fetch_users.output.status_code == 200) and "
                    "(steps.count_users.output.result > 0) and "
                    '(steps.fetch_users.output.body != "")'
                ),
                "if_true": ["found_users"],
                "if_false": ["no_users"],
            },
        },
        {
            "id": "found_users",
            "type": "script",
            "depends_on": ["check_conditions"],
            "config": {
                "expression": '"SUCCESS: found " + str(steps.count_users.output.result) + " users"'
            },        },
        {
            "id": "no_users",
            "type": "script",
            "depends_on": ["check_conditions"],
            "config": {
                "expression": "\"FAILED: status=\" + str(steps.fetch_users.output.status_code)"
            },        },
    ],
}


async def seed() -> None:
    async with SessionLocal() as session:
        async with session.begin():
            existing = await session.scalar(select(Tenant).where(Tenant.slug == "flowforge"))

    if existing is not None:
        async with tenant_scoped_session(existing.id) as session:
            existing_wf = await session.scalar(
                select(Workflow).where(
                    Workflow.tenant_id == existing.id,
                    Workflow.name == "Conditional Operators Demo",
                )
            )
            if existing_wf is not None:
                print("Tenant 'flowforge' already has all seed workflows -- skipping.")
                return
            admin = await session.scalar(
                select(User).where(
                    User.tenant_id == existing.id,
                    User.email == "admin@flowforge.test",
                )
            )
            if admin is None:
                print("Admin user not found -- skipping re-seed.")
                return
            await _seed_workflows(session, existing.id, admin.id)
            print("Seeded missing workflows into existing tenant 'flowforge'.")
            return

    # Fresh seed: tenant + users + workflows
    async with SessionLocal() as session:
        async with session.begin():
            tenant = Tenant(name="FlowForge", slug="flowforge")
            session.add(tenant)
            await session.flush()
            tenant_id = tenant.id

    async with tenant_scoped_session(tenant_id) as session:
        admin = User(
            tenant_id=tenant_id,
            email="admin@flowforge.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.ADMIN,
        )
        editor = User(
            tenant_id=tenant_id,
            email="editor@flowforge.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.EDITOR,
        )
        viewer = User(
            tenant_id=tenant_id,
            email="viewer@flowforge.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.VIEWER,
        )
        session.add_all([admin, editor, viewer])
        await session.flush()

        await _seed_workflows(session, tenant_id, admin.id)

    print(f"Seeded tenant '{tenant_id}' (flowforge) with 3 users and 6 workflows.")


async def _seed_workflows(session, tenant_id, created_by_id):
    """Create 6 example workflows showcasing different DAG patterns."""
    await _add_workflow(
        session, tenant_id, created_by_id,
        "Sample Workflow (fetch to delay)", SAMPLE_DAG,
    )
    await _add_workflow(
        session, tenant_id, created_by_id,
        "Parallel Fetch", PARALLEL_DAG,
    )
    await _add_workflow(
        session, tenant_id, created_by_id,
        "Conditional Example", CONDITIONAL_DAG,
    )
    await _add_workflow(
        session, tenant_id, created_by_id,
        "Failure Demo (timeout cascade)", FAILURE_DEMO_DAG,
    )
    wf = await _add_workflow(
        session, tenant_id, created_by_id,
        "Scheduled Heartbeat (every 5min)", CRON_DAG,
    )
    schedule = Schedule(
        tenant_id=tenant_id,
        workflow_id=wf.id,
        cron_expr="*/5 * * * *",
        timezone="UTC",
    )
    session.add(schedule)
    await session.flush()
    await _add_workflow(
        session, tenant_id, created_by_id,
        "Conditional Operators Demo", CONDITIONAL_OPERATORS_DAG,
    )

    return wf


async def _add_workflow(session, tenant_id, created_by_id, name, dag):
    workflow = Workflow(
        tenant_id=tenant_id,
        name=name,
        description="Seeded example workflow.",
        created_by=created_by_id,
    )
    session.add(workflow)
    await session.flush()

    version = WorkflowVersion(
        tenant_id=tenant_id,
        workflow_id=workflow.id,
        version_number=1,
        dag_definition=dag,
        created_by=created_by_id,
    )
    session.add(version)
    await session.flush()

    workflow.current_version_id = version.id
    return workflow


if __name__ == "__main__":
    asyncio.run(seed())
