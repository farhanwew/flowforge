"""Idempotent seed helper for FlowForge D1/SQLite.

Creates:
- Tenant `flowforge`
- 3 users (`admin@flowforge.test`, `editor@flowforge.test`, `viewer@flowforge.test`)
  with password `flowforge-dev-password` (PBKDF2-HMAC-SHA256)
- 6 example workflows showcasing HTTP, delay, parallel, conditional, failure,
  and scheduled patterns.

Usage:
  uv run python -m app.seed --sql > migrations_d1/seed.sql
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

from app.auth.security import hash_password, hash_password_sync
from app.db import Database, SqliteDatabase, dump_json, format_dt, utc_now
from app.models import Role

SEED_PASSWORD = "flowforge-dev-password"  # noqa: S105 — dev-only seed credential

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
            "config": {
                "expression": '"heartbeat ok at " + str(steps["ping"]["output"]["status_code"])'
            },
        },
    ],
}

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
            "config": {"expression": 'len(steps["fetch_users"]["output"]["body"])'},
        },
        {
            "id": "check_conditions",
            "type": "conditional",
            "depends_on": ["count_users"],
            "config": {
                "expression": (
                    '(steps["fetch_users"]["output"]["status_code"] == 200) and '
                    '(steps["count_users"]["output"]["result"] > 0)'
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
                "expression": (
                    '"SUCCESS: found " + str(steps["count_users"]["output"]["result"]) + " users"'
                )
            },
        },
        {
            "id": "no_users",
            "type": "script",
            "depends_on": ["check_conditions"],
            "config": {
                "expression": (
                    '"FAILED: status=" + str(steps["fetch_users"]["output"]["status_code"])'
                )
            },
        },
    ],
}

SEED_WORKFLOWS = [
    ("Sample Workflow (fetch to delay)", SAMPLE_DAG, False),
    ("Parallel Fetch", PARALLEL_DAG, False),
    ("Conditional Example", CONDITIONAL_DAG, False),
    ("Failure Demo (timeout cascade)", FAILURE_DEMO_DAG, False),
    ("Scheduled Heartbeat (every 5min)", CRON_DAG, True),
    ("Conditional Operators Demo", CONDITIONAL_OPERATORS_DAG, False),
]


async def seed_db(db: Database) -> None:
    existing = await db.fetch_one("SELECT id FROM tenants WHERE slug = 'flowforge'")
    if existing is not None:
        return

    tenant_id = str(uuid.uuid4())
    admin_id = str(uuid.uuid4())
    editor_id = str(uuid.uuid4())
    viewer_id = str(uuid.uuid4())
    now_str = format_dt(utc_now())
    pw_hash = await hash_password(SEED_PASSWORD)

    stmts: list[tuple[str, tuple]] = [
        (
            "INSERT INTO tenants (id, name, slug, created_at) VALUES (?, ?, ?, ?)",
            (tenant_id, "FlowForge", "flowforge", now_str),
        ),
        (
            """
            INSERT INTO users (id, tenant_id, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (admin_id, tenant_id, "admin@flowforge.test", pw_hash, Role.ADMIN.value, now_str),
        ),
        (
            """
            INSERT INTO users (id, tenant_id, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (editor_id, tenant_id, "editor@flowforge.test", pw_hash, Role.EDITOR.value, now_str),
        ),
        (
            """
            INSERT INTO users (id, tenant_id, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (viewer_id, tenant_id, "viewer@flowforge.test", pw_hash, Role.VIEWER.value, now_str),
        ),
    ]

    for name, dag, add_schedule in SEED_WORKFLOWS:
        wf_id = str(uuid.uuid4())
        ver_id = str(uuid.uuid4())
        stmts.append(
            (
                """
                INSERT INTO workflows (
                    id, tenant_id, name, description, current_version_id,
                    created_by, created_at, updated_at, is_active, lock_version
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)
                """,
                (
                    wf_id,
                    tenant_id,
                    name,
                    "Seeded example workflow.",
                    ver_id,
                    admin_id,
                    now_str,
                    now_str,
                ),
            )
        )
        stmts.append(
            (
                """
                INSERT INTO workflow_versions (
                    id, tenant_id, workflow_id, version_number,
                    dag_definition, created_by, created_at
                )
                VALUES (?, ?, ?, 1, ?, ?, ?)
                """,
                (ver_id, tenant_id, wf_id, dump_json(dag), admin_id, now_str),
            )
        )
        if add_schedule:
            stmts.append(
                (
                    """
                    INSERT INTO schedules (
                        id, tenant_id, workflow_id, cron_expr, timezone, active, created_at
                    )
                    VALUES (?, ?, ?, '*/5 * * * *', 'UTC', 1, ?)
                    """,
                    (str(uuid.uuid4()), tenant_id, wf_id, now_str),
                )
            )

    await db.batch(stmts)


def _sql_literal(val: str) -> str:
    return "'" + val.replace("'", "''") + "'"


def generate_seed_sql() -> str:
    """Emit idempotent SQL statements suitable for `wrangler d1 execute --file`."""
    # Fixed deterministic UUIDs so re-running with INSERT OR IGNORE is idempotent.
    ns = uuid.UUID("a4b2b100-0000-4000-8000-000000000000")
    tenant_id = str(uuid.uuid5(ns, "tenant:flowforge"))
    admin_id = str(uuid.uuid5(ns, "user:admin@flowforge.test"))
    editor_id = str(uuid.uuid5(ns, "user:editor@flowforge.test"))
    viewer_id = str(uuid.uuid5(ns, "user:viewer@flowforge.test"))
    now_str = format_dt(utc_now()) or "2026-12-15T00:00:00.000000Z"
    pw_hash = hash_password_sync(SEED_PASSWORD)

    q = _sql_literal
    lines = [
        "-- FlowForge demo seed for Cloudflare D1 (idempotent via INSERT OR IGNORE).",
        "-- Login: tenant=flowforge, email=admin@flowforge.test, password=flowforge-dev-password",
        "",
        (
            "INSERT OR IGNORE INTO tenants (id, name, slug, created_at) "
            f"VALUES ({q(tenant_id)}, 'FlowForge', 'flowforge', {q(now_str)});"
        ),
        (
            "INSERT OR IGNORE INTO users "
            "(id, tenant_id, email, password_hash, role, created_at) "
            f"VALUES ({q(admin_id)}, {q(tenant_id)}, 'admin@flowforge.test', "
            f"{q(pw_hash)}, 'admin', {q(now_str)});"
        ),
        (
            "INSERT OR IGNORE INTO users "
            "(id, tenant_id, email, password_hash, role, created_at) "
            f"VALUES ({q(editor_id)}, {q(tenant_id)}, 'editor@flowforge.test', "
            f"{q(pw_hash)}, 'editor', {q(now_str)});"
        ),
        (
            "INSERT OR IGNORE INTO users "
            "(id, tenant_id, email, password_hash, role, created_at) "
            f"VALUES ({q(viewer_id)}, {q(tenant_id)}, 'viewer@flowforge.test', "
            f"{q(pw_hash)}, 'viewer', {q(now_str)});"
        ),
    ]

    for name, dag, add_schedule in SEED_WORKFLOWS:
        wf_id = str(uuid.uuid5(ns, f"workflow:{name}"))
        ver_id = str(uuid.uuid5(ns, f"version:{name}:1"))
        dag_json = json.dumps(dag)
        lines.append(
            "INSERT OR IGNORE INTO workflows "
            "(id, tenant_id, name, description, current_version_id, "
            "created_by, created_at, updated_at, is_active, lock_version) "
            f"VALUES ({q(wf_id)}, {q(tenant_id)}, {q(name)}, "
            f"'Seeded example workflow.', {q(ver_id)}, {q(admin_id)}, "
            f"{q(now_str)}, {q(now_str)}, 1, 1);"
        )
        lines.append(
            "INSERT OR IGNORE INTO workflow_versions "
            "(id, tenant_id, workflow_id, version_number, "
            "dag_definition, created_by, created_at) "
            f"VALUES ({q(ver_id)}, {q(tenant_id)}, {q(wf_id)}, 1, "
            f"{q(dag_json)}, {q(admin_id)}, {q(now_str)});"
        )
        if add_schedule:
            sched_id = str(uuid.uuid5(ns, f"schedule:{name}"))
            lines.append(
                "INSERT OR IGNORE INTO schedules "
                "(id, tenant_id, workflow_id, cron_expr, timezone, active, created_at) "
                f"VALUES ({q(sched_id)}, {q(tenant_id)}, {q(wf_id)}, "
                f"'*/5 * * * *', 'UTC', 1, {q(now_str)});"
            )

    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if "--sql" in sys.argv:
        print(generate_seed_sql(), end="")
    else:
        db = SqliteDatabase(":memory:")
        db.apply_migrations()
        asyncio.run(seed_db(db))
        print("Verified D1 seed against in-memory SQLite successfully.")
