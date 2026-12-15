"""Executes a claimed run against D1: loads the pinned workflow_version's DAG,
seeds run_steps as pending, executes the DAG with real-time per-step persistence
to D1 (which the SSE stream observes immediately), and finalizes the run."""

import json
import uuid

from app.db import Database, dump_json, format_dt, load_json, utc_now
from app.engine.exceptions import WorkflowTimeoutError
from app.engine.executor import execute_dag
from app.engine.results import StepResult
from app.engine.steps import TRIGGER_CONTEXT_KEY
from app.engine.validator import parse_and_validate
from app.models.run import RunStatus
from app.models.run_step import StepStatus
from app.worker.claim import claim_specific_run

_STEP_STATUS_MAP = {
    "succeeded": StepStatus.SUCCEEDED,
    "failed": StepStatus.FAILED,
    "skipped": StepStatus.SKIPPED,
    "timed_out": StepStatus.TIMED_OUT,
}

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
    db: Database,
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    step_key: str | None,
    level: str,
    message: str,
    metadata: dict | None = None,
) -> None:
    await db.execute(
        """
        INSERT INTO execution_logs (id, ts, tenant_id, run_id, step_key, level, message, metadata)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            format_dt(utc_now()),
            str(tenant_id),
            str(run_id),
            step_key or "",
            level,
            message,
            dump_json(metadata) if metadata else None,
        ),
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


def _step_result_message(step_id: str, stype: str, result: StepResult) -> tuple[str, dict]:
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


async def claim_and_execute_run(db: Database, run_id: uuid.UUID) -> bool:
    """Atomically claim `run_id` and execute it if won. Safe for concurrent
    invocation from both ctx.waitUntil() and cron ticks."""
    if not await claim_specific_run(db, run_id):
        return False
    await execute_claimed_run(db, run_id)
    return True


async def execute_claimed_run(db: Database, run_id: uuid.UUID) -> None:
    tenant_id, dag_definition, trigger_payload = await _load_run_and_dag(db, run_id)
    dag = parse_and_validate(dag_definition)
    initial_context = (
        {TRIGGER_CONTEXT_KEY: StepResult(status="succeeded", output=trigger_payload)}
        if trigger_payload is not None
        else None
    )

    step_infos = {s.id: {"type": s.type, "config": s.config} for s in dag.steps}

    await _seed_pending_steps(db, tenant_id, run_id, dag.steps)

    await _write_log(
        db,
        tenant_id,
        run_id,
        None,
        "info",
        "Workflow started",
        {"event": "run_started", "step_count": len(dag.steps)},
    )

    async def on_step_start(step_id: str) -> None:
        info = step_infos.get(step_id, {})
        await _persist_step_start(db, tenant_id, run_id, step_id, info)

    async def on_step_result(step_id: str, result: StepResult) -> None:
        info = step_infos.get(step_id, {})
        await _persist_step_result(db, tenant_id, run_id, step_id, result, info)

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
    except Exception as e:  # noqa: BLE001
        final_status = RunStatus.FAILED
        error_message = f"unexpected engine error: {e}"

    await _finalize_run(db, run_id, final_status, error_message)
    await _write_log(
        db,
        tenant_id,
        run_id,
        None,
        "info" if final_status == RunStatus.SUCCEEDED else "error",
        f"Workflow {final_status.value}",
        {
            "event": "run_finished",
            "status": final_status.value,
            "error": error_message or None,
        },
    )


async def _load_run_and_dag(db: Database, run_id: uuid.UUID) -> tuple[uuid.UUID, dict, dict | None]:
    row = await db.fetch_one(
        """
        SELECT r.tenant_id, r.trigger_payload, wv.dag_definition
        FROM runs r
        JOIN workflow_versions wv ON wv.id = r.workflow_version_id
        WHERE r.id = ?
        """,
        (str(run_id),),
    )
    if row is None:
        raise RuntimeError(f"run {run_id} not found")
    return (
        uuid.UUID(row["tenant_id"]),
        load_json(row["dag_definition"]),
        load_json(row.get("trigger_payload")),
    )


async def _seed_pending_steps(
    db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID, steps: list
) -> None:
    statements = [
        (
            """
            INSERT INTO run_steps (id, tenant_id, run_id, step_key, type, status, attempts)
            VALUES (?, ?, ?, ?, ?, 'pending', 0)
            """,
            (str(uuid.uuid4()), str(tenant_id), str(run_id), step.id, step.type),
        )
        for step in steps
    ]
    await db.batch(statements)


async def _persist_step_start(
    db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID, step_id: str, step_info: dict
) -> None:
    stype = step_info.get("type", "unknown")
    now_str = format_dt(utc_now())
    await db.batch(
        [
            (
                """
                UPDATE run_steps
                SET status = 'running', started_at = ?
                WHERE run_id = ? AND tenant_id = ? AND step_key = ?
                """,
                (now_str, str(run_id), str(tenant_id), step_id),
            ),
            (
                "UPDATE runs SET heartbeat_at = ? WHERE id = ?",
                (now_str, str(run_id)),
            ),
        ]
    )
    await _write_log(
        db,
        tenant_id,
        run_id,
        step_id,
        "info",
        _step_start_message(step_id, stype, step_info.get("config", {})),
        {"event": "step_started", "step_type": stype},
    )


async def _persist_step_result(
    db: Database,
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    step_id: str,
    result: StepResult,
    step_info: dict,
) -> None:
    stype = step_info.get("type", "unknown")
    step_status = _STEP_STATUS_MAP[result.status]
    now_str = format_dt(utc_now())
    await db.batch(
        [
            (
                """
                UPDATE run_steps
                SET status = ?, output = ?, error = ?, attempts = ?, finished_at = ?
                WHERE run_id = ? AND tenant_id = ? AND step_key = ?
                """,
                (
                    step_status.value,
                    dump_json(result.output),
                    result.error,
                    result.attempts,
                    now_str,
                    str(run_id),
                    str(tenant_id),
                    step_id,
                ),
            ),
            (
                "UPDATE runs SET heartbeat_at = ? WHERE id = ?",
                (now_str, str(run_id)),
            ),
        ]
    )
    message, metadata = _step_result_message(step_id, stype, result)
    if result.error:
        metadata["error"] = result.error
    if result.attempts > 1:
        metadata["attempts"] = result.attempts

    await _write_log(
        db,
        tenant_id,
        run_id,
        step_id,
        _LOG_LEVEL_MAP[result.status],
        message,
        metadata,
    )


async def _finalize_run(
    db: Database, run_id: uuid.UUID, run_status: RunStatus, error: str | None
) -> None:
    now_str = format_dt(utc_now())
    await db.execute(
        """
        UPDATE runs
        SET status = ?, error = ?, finished_at = ?, heartbeat_at = ?
        WHERE id = ?
        """,
        (run_status.value, error, now_str, now_str, str(run_id)),
    )
