"""Executes a claimed run: loads the pinned workflow_version's DAG, seeds
run_steps as pending, runs the engine with a callback that persists +
pg_notify's each step's FINAL status the moment it's known (real-time, not
batched — see executor.py), then finalizes the run's own status.

All run_steps/execution_logs writes go through tenant_scoped_session, once
the run's tenant_id is known — this is the busiest write path in the system
and it stays under RLS with the correct tenant, per Prompts/02-dag-engine.md.
"""

import json
import uuid

from sqlalchemy import text

from app.db import AdminSessionLocal, tenant_scoped_session
from app.engine.exceptions import WorkflowTimeoutError
from app.engine.executor import execute_dag
from app.engine.results import StepResult
from app.engine.validator import parse_and_validate
from app.models.run import RunStatus
from app.models.run_step import StepStatus

_STEP_STATUS_MAP = {
    "succeeded": StepStatus.SUCCEEDED,
    "failed": StepStatus.FAILED,
    "skipped": StepStatus.SKIPPED,
    "timed_out": StepStatus.TIMED_OUT,
}


async def execute_claimed_run(run_id: uuid.UUID) -> None:
    tenant_id, dag_definition = await _load_run_and_dag(run_id)
    dag = parse_and_validate(dag_definition)

    await _seed_pending_steps(tenant_id, run_id, dag.steps)

    async def on_step_result(step_id: str, result: StepResult) -> None:
        await _persist_step_result(tenant_id, run_id, step_id, result)

    final_status = RunStatus.SUCCEEDED
    error_message: str | None = None
    try:
        results = await execute_dag(dag, on_step_result=on_step_result)
        if any(r.status in ("failed", "timed_out") for r in results.values()):
            final_status = RunStatus.FAILED
            error_message = "one or more steps failed"
    except WorkflowTimeoutError as e:
        final_status = RunStatus.TIMED_OUT
        error_message = str(e)
    except Exception as e:  # noqa: BLE001 — an unexpected engine bug must still
        # finalize the run rather than leave it stuck 'running' forever.
        final_status = RunStatus.FAILED
        error_message = f"unexpected engine error: {e}"

    await _finalize_run(run_id, final_status, error_message)


async def _load_run_and_dag(run_id: uuid.UUID) -> tuple[uuid.UUID, dict]:
    # Cross-tenant-safe: reads by primary key id, which we already have from
    # the claim step, before we know (or can scope by) the run's tenant.
    async with AdminSessionLocal() as session:
        result = await session.execute(
            text(
                """
                SELECT r.tenant_id, wv.dag_definition
                FROM runs r
                JOIN workflow_versions wv ON wv.id = r.workflow_version_id
                WHERE r.id = :run_id
                """
            ),
            {"run_id": str(run_id)},
        )
        row = result.one()
        return row.tenant_id, row.dag_definition


async def _seed_pending_steps(tenant_id: uuid.UUID, run_id: uuid.UUID, steps: list) -> None:
    async with tenant_scoped_session(tenant_id) as session:
        for step in steps:
            await session.execute(
                text(
                    """
                    INSERT INTO run_steps (id, tenant_id, run_id, step_key, type, status, attempts)
                    VALUES (gen_random_uuid(), :tenant_id, :run_id, :step_key, :type, 'pending', 0)
                    """
                ),
                {
                    "tenant_id": str(tenant_id),
                    "run_id": str(run_id),
                    "step_key": step.id,
                    "type": step.type,
                },
            )


async def _persist_step_result(
    tenant_id: uuid.UUID, run_id: uuid.UUID, step_id: str, result: StepResult
) -> None:
    status = _STEP_STATUS_MAP[result.status]
    output_json = json.dumps(result.output) if result.output is not None else None
    async with tenant_scoped_session(tenant_id) as session:
        # CAST(:output AS jsonb), not :output::jsonb — SQLAlchemy's text()
        # uses "::" for escaping a literal colon, so a bind param immediately
        # followed by a Postgres "::" cast is silently NOT recognized as a
        # bind param at all (it's left in the compiled SQL as literal text,
        # which then fails as a syntax error since asyncpg never receives a
        # value for it). CAST(...) avoids the ambiguity entirely.
        await session.execute(
            text(
                """
                UPDATE run_steps
                SET status = :status, output = CAST(:output AS jsonb), error = :error,
                    attempts = :attempts, finished_at = now()
                WHERE run_id = :run_id AND step_key = :step_key
                """
            ),
            {
                "status": status.value,
                "output": output_json,
                "error": result.error,
                "attempts": result.attempts,
                "run_id": str(run_id),
                "step_key": step_id,
            },
        )
        # pg_notify(), not NOTIFY channel, 'payload' — NOTIFY is a utility
        # statement and rejects bind parameters (same bug class as branch
        # 01's SET LOCAL $1). Payload stays tiny (ids + status), never log
        # lines or step output — Postgres caps NOTIFY payloads at 8000 bytes.
        await session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {
                "channel": f"run_{run_id.hex}",
                "payload": json.dumps(
                    {"run_id": str(run_id), "step_key": step_id, "status": status.value}
                ),
            },
        )


async def _finalize_run(run_id: uuid.UUID, status: RunStatus, error: str | None) -> None:
    async with AdminSessionLocal() as session:
        async with session.begin():
            await session.execute(
                text(
                    "UPDATE runs SET status = :status, error = :error, finished_at = now() "
                    "WHERE id = :run_id"
                ),
                {"status": status.value, "error": error, "run_id": str(run_id)},
            )
            await session.execute(
                text("SELECT pg_notify(:channel, :payload)"),
                {
                    "channel": f"run_{run_id.hex}",
                    "payload": json.dumps({"run_id": str(run_id), "run_status": status.value}),
                },
            )
