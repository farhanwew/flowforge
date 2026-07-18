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
from app.engine.steps import TRIGGER_CONTEXT_KEY
from app.engine.validator import parse_and_validate
from app.models.run import RunStatus
from app.models.run_step import StepStatus
from app.runs.sse import tenant_activity_channel

_STEP_STATUS_MAP = {
    "succeeded": StepStatus.SUCCEEDED,
    "failed": StepStatus.FAILED,
    "skipped": StepStatus.SKIPPED,
    "timed_out": StepStatus.TIMED_OUT,
}

# error/timed_out steps log at ERROR; everything else (succeeded, skipped --
# a conditional branch not taken, or cancelled by a sibling's failure, is
# routine, not a problem) logs at INFO. See app/models/execution_log.py.
_LOG_LEVEL_MAP = {
    "succeeded": "info",
    "skipped": "info",
    "failed": "error",
    "timed_out": "error",
}


def _truncate(s: str, max_len: int) -> str:
    if len(s) <= max_len:
        return s
    return s[:max_len] + "..."


async def _write_log(
    tenant_id: uuid.UUID, run_id: uuid.UUID, step_key: str | None,
    level: str, message: str, metadata: dict | None = None,
) -> None:
    metadata_json = json.dumps(metadata) if metadata else None
    async with tenant_scoped_session(tenant_id) as session:
        await session.execute(
            text(
                """
                INSERT INTO execution_logs (id, ts, tenant_id, run_id, step_key, level,
                    message, metadata)
                VALUES (gen_random_uuid(), now(), :tenant_id, :run_id, :step_key, :level,
                    :message, CAST(:metadata AS jsonb))
                """
            ),
            {
                "tenant_id": str(tenant_id),
                "run_id": str(run_id),
                "step_key": step_key or "",
                "level": level,
                "message": message,
                "metadata": metadata_json,
            },
        )


def _step_start_message(step_id: str, stype: str, config: dict) -> str:
    if stype == "http":
        method = config.get("method", "GET")
        url = config.get("url", "")
        short_url = url[:80] + ("..." if len(url) > 80 else "")
        return f"HTTP {method} {short_url}"
    if stype == "delay":
        ms = config.get("duration_ms", 0)
        return f"delay {ms}ms"
    if stype == "conditional":
        expr = config.get("expression", "")
        short_expr = expr[:60] + ("..." if len(expr) > 60 else "")
        return f"if {short_expr}" if short_expr else "conditional"
    if stype == "script":
        expr = config.get("expression", "")
        short_expr = expr[:60] + ("..." if len(expr) > 60 else "")
        return f"script: {short_expr}" if short_expr else "script"
    return f"{stype}"


def _step_result_message(
    step_id: str, stype: str, result: StepResult,
) -> tuple[str, dict]:
    metadata: dict[str, object] = {}
    output = result.output

    if output:
        preview = _truncate(json.dumps(output), 500)
        metadata["output_preview"] = preview

    if output and stype == "http" and "status_code" in output:
        sc = output["status_code"]
        dur = output.get("duration_ms", "?")
        metadata["status_code"] = sc
        metadata["duration_ms"] = output.get("duration_ms")
        metadata["content_type"] = output.get("content_type")
        metadata["response_size"] = output.get("response_size")
        return f"HTTP response received\nStatus: {sc}\nDuration: {dur} ms", metadata

    if output and stype == "delay" and "duration_ms" in output:
        metadata["duration_ms"] = output["duration_ms"]
        return f"waited {output['duration_ms']}ms", metadata

    if output and stype == "conditional" and "branch" in output:
        branch = output["branch"]
        value = output.get("value")
        metadata["branch"] = branch
        metadata["value"] = value
        return f"Condition evaluated\nResult: {branch} ({value})", metadata

    if output and stype == "script" and "result" in output:
        metadata["result"] = output["result"]
        return f"result: {output['result']}", metadata

    if result.status == "skipped":
        return f"skipped: {result.error}", metadata

    return f"{stype} {result.status}", metadata


async def execute_claimed_run(run_id: uuid.UUID) -> None:
    tenant_id, dag_definition, trigger_payload = await _load_run_and_dag(run_id)
    dag = parse_and_validate(dag_definition)
    initial_context = (
        {TRIGGER_CONTEXT_KEY: StepResult(status="succeeded", output=trigger_payload)}
        if trigger_payload is not None
        else None
    )

    step_infos = {
        s.id: {"type": s.type, "config": s.config}
        for s in dag.steps
    }

    await _seed_pending_steps(tenant_id, run_id, dag.steps)

    await _write_log(
        tenant_id, run_id, None, "info",
        "Workflow started",
        {"event": "run_started", "step_count": len(dag.steps)},
    )

    async def on_step_start(step_id: str) -> None:
        info = step_infos.get(step_id, {})
        await _persist_step_start(tenant_id, run_id, step_id, info)

    async def on_step_result(step_id: str, result: StepResult) -> None:
        info = step_infos.get(step_id, {})
        await _persist_step_result(tenant_id, run_id, step_id, result, info)

    final_status = RunStatus.SUCCEEDED
    error_message: str | None = None
    try:
        results = await execute_dag(
            dag,
            on_step_result=on_step_result,
            on_step_start=on_step_start,
            initial_context=initial_context,
        )
        if any(r.status in ("failed", "timed_out") for r in results.values()):
            final_status = RunStatus.FAILED
            error_message = "one or more steps failed"
    except WorkflowTimeoutError as e:
        final_status = RunStatus.TIMED_OUT
        error_message = str(e)
    except Exception as e:
        final_status = RunStatus.FAILED
        error_message = f"unexpected engine error: {e}"

    await _finalize_run(tenant_id, run_id, final_status, error_message)
    await _write_log(
        tenant_id, run_id, None,
        "info" if final_status == RunStatus.SUCCEEDED else "error",
        f"Workflow {final_status.value}",
        {
            "event": "run_finished",
            "status": final_status.value,
            "error": error_message or None,
        },
    )


async def _load_run_and_dag(run_id: uuid.UUID) -> tuple[uuid.UUID, dict, dict | None]:
    # Cross-tenant-safe: reads by primary key id, which we already have from
    # the claim step, before we know (or can scope by) the run's tenant.
    async with AdminSessionLocal() as session:
        result = await session.execute(
            text(
                """
                SELECT r.tenant_id, r.trigger_payload, wv.dag_definition
                FROM runs r
                JOIN workflow_versions wv ON wv.id = r.workflow_version_id
                WHERE r.id = :run_id
                """
            ),
            {"run_id": str(run_id)},
        )
        row = result.one()
        return row.tenant_id, row.dag_definition, row.trigger_payload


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


async def _persist_step_start(
    tenant_id: uuid.UUID, run_id: uuid.UUID, step_id: str, step_info: dict
) -> None:
    stype = step_info.get("type", "unknown")
    async with tenant_scoped_session(tenant_id) as session:
        await session.execute(
            text(
                """
                UPDATE run_steps SET status = 'running', started_at = now()
                WHERE run_id = :run_id AND step_key = :step_key
                """
            ),
            {"run_id": str(run_id), "step_key": step_id},
        )
        await session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {
                "channel": f"run_{run_id.hex}",
                "payload": json.dumps(
                    {"run_id": str(run_id), "step_key": step_id, "status": "running"}
                ),
            },
        )
    await _write_log(
        tenant_id, run_id, step_id, "info",
        _step_start_message(step_id, stype, step_info.get("config", {})),
        {"event": "step_started", "step_type": stype},
    )


async def _persist_step_result(
    tenant_id: uuid.UUID, run_id: uuid.UUID, step_id: str,
    result: StepResult, step_info: dict,
) -> None:
    stype = step_info.get("type", "unknown")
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
        # execution_logs: two rows per step (started via _persist_step_start,
        # completed here) + structured metadata from step output.
        message, metadata = _step_result_message(step_id, stype, result)
        if result.error:
            metadata["error"] = result.error
        if result.attempts > 1:
            metadata["attempts"] = result.attempts

        await _write_log(
            tenant_id, run_id, step_id, _LOG_LEVEL_MAP[result.status],
            message, metadata,
        )


async def _finalize_run(
    tenant_id: uuid.UUID, run_id: uuid.UUID, status: RunStatus, error: str | None
) -> None:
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
            await session.execute(
                text("SELECT pg_notify(:channel, '')"),
                {"channel": tenant_activity_channel(tenant_id)},
            )
