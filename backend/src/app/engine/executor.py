"""Dependency-driven DAG execution — not level-barriered. Each step is one
asyncio.Task that awaits only its own predecessors, so an unrelated slow
sibling never blocks a step whose actual dependencies are already done. See
Prompts/02-dag-engine.md for why level-based `gather` per level was rejected.

Partial-failure policy (decided, not left implicit): once any step
exhausts its retries, ALL other in-flight/not-yet-started steps are
cancelled — implemented via asyncio.TaskGroup, which cancels every sibling
task the moment one raises. Steps that never got to run because of this are
recorded as `skipped` with an error note distinguishing "cancelled due to a
sibling's failure" from a genuine conditional-branch skip.

`on_step_result`, if given, is awaited the MOMENT each step reaches its
final status — not batched until the whole DAG finishes. This is what makes
"steps light up in real time" (section C) actually true: the worker passes
a callback here that persists to run_steps and pg_notify's immediately,
rather than the dashboard only finding out once the entire run is over.

`on_step_start`, if given, is awaited right before a step's first real
attempt (after the skip check, before `_run_with_retry`) -- not fired for a
step that gets skipped, since it never actually starts. This is what lets
the worker record `started_at`/status='running' (Prompts/08-workflow-
completeness.md item 3 -- per-step duration needs a start timestamp that
nothing wrote before this) and notify a 'running' delta, so a step
visually goes pending -> running -> final instead of jumping straight from
invisible to done.
"""

import asyncio
from collections.abc import Awaitable, Callable

from app.engine.exceptions import StepExecutionError, WorkflowTimeoutError
from app.engine.results import StepResult
from app.engine.schema import DAGDefinition, StepDefinition
from app.engine.steps import run_step as default_run_step

StepRunner = Callable[[StepDefinition, dict[str, StepResult]], Awaitable[dict]]
StepResultCallback = Callable[[str, StepResult], Awaitable[None]]
StepStartCallback = Callable[[str], Awaitable[None]]


async def execute_dag(
    dag: DAGDefinition,
    run_step: StepRunner = default_run_step,
    on_step_result: StepResultCallback | None = None,
    on_step_start: StepStartCallback | None = None,
    initial_context: dict[str, StepResult] | None = None,
) -> dict[str, StepResult]:
    """Runs every step in `dag`, respecting depends_on, and returns the final
    StepResult per step id. Raises WorkflowTimeoutError if the global
    timeout fires. A step failure does not raise out of this function — it's
    recorded in the returned results; check for any status in
    ('failed', 'timed_out') to determine overall run outcome.

    `initial_context` seeds `results` before any step runs -- runner.py
    uses this to carry the run's trigger payload in under
    steps.TRIGGER_CONTEXT_KEY, without it being a real DAG step (it has no
    entry in `steps_by_id`/`events` below, so it's inert for dependency
    resolution/skip logic -- run_step handlers are the only thing that
    ever reads it back out). See Prompts/22-webhook-trigger-payload.md."""
    results: dict[str, StepResult] = dict(initial_context) if initial_context else {}
    events = {step.id: asyncio.Event() for step in dag.steps}
    steps_by_id = {step.id: step for step in dag.steps}

    async def record(step_id: str, result: StepResult) -> None:
        results[step_id] = result
        if on_step_result is not None:
            await on_step_result(step_id, result)

    async def run_one(step: StepDefinition) -> None:
        try:
            for dep_id in step.depends_on:
                await events[dep_id].wait()

            skip_reason = _skip_reason(step, steps_by_id, results)
            if skip_reason is not None:
                await record(step.id, StepResult(status="skipped", error=skip_reason))
                return

            if on_step_start is not None:
                await on_step_start(step.id)
            await _run_with_retry(step, results, run_step, record)
        finally:
            events[step.id].set()

    try:
        async with asyncio.timeout(dag.timeout_ms / 1000):
            async with asyncio.TaskGroup() as tg:
                for step in dag.steps:
                    tg.create_task(run_one(step))
    except* StepExecutionError:
        # Expected: a step's own retries were exhausted. Its result is
        # already recorded; TaskGroup has already cancelled the rest.
        pass
    except* TimeoutError:
        # asyncio.timeout() raises plain TimeoutError on expiry (not
        # asyncio.CancelledError) — this is the global workflow timeout.
        # (except* here, not except, because a try can't mix except and
        # except* — TaskGroup above requires except* for StepExecutionError.)
        for step_id in steps_by_id:
            if step_id not in results:
                await record(
                    step_id, StepResult(status="timed_out", error="global workflow timeout")
                )
        raise WorkflowTimeoutError(f"workflow exceeded {dag.timeout_ms}ms") from None

    # Anything still missing a result was cancelled by TaskGroup when a
    # sibling failed, before it got a chance to run.
    for step_id in steps_by_id:
        if step_id not in results:
            await record(
                step_id,
                StepResult(status="skipped", error="cancelled due to a sibling step's failure"),
            )

    return results


def _skip_reason(
    step: StepDefinition, steps_by_id: dict[str, StepDefinition], results: dict[str, StepResult]
) -> str | None:
    for dep_id in step.depends_on:
        dep_result = results.get(dep_id)
        if dep_result is None:
            continue  # cancelled concurrently; the outer loop will handle it
        if dep_result.status in ("failed", "timed_out", "skipped"):
            return f"upstream step '{dep_id}' did not succeed"

        dep_step = steps_by_id[dep_id]
        if dep_step.type == "conditional" and dep_result.output is not None:
            cfg = dep_step.typed_config()
            branch_taken = dep_result.output.get("branch")
            inactive = cfg.if_false if branch_taken == "if_true" else cfg.if_true
            if step.id in inactive:
                return f"conditional '{dep_id}' did not take the branch containing this step"
    return None


async def _run_with_retry(
    step: StepDefinition,
    results: dict[str, StepResult],
    run_step: StepRunner,
    record: Callable[[str, StepResult], Awaitable[None]],
) -> None:
    retry = step.retry
    delay = retry.initial_delay_ms / 1000
    last_error: Exception | None = None
    timed_out = False

    for attempt in range(1, retry.max_attempts + 1):
        try:
            output = await asyncio.wait_for(
                run_step(step, results), timeout=step.timeout_ms / 1000
            )
            await record(step.id, StepResult(status="succeeded", output=output, attempts=attempt))
            return
        except TimeoutError as e:
            last_error = e
            timed_out = True
        except Exception as e:  # noqa: BLE001 — any step failure is retryable
            last_error = e
            timed_out = False

        if attempt < retry.max_attempts:
            await asyncio.sleep(delay)
            if retry.backoff == "exponential":
                delay = min(delay * 2, retry.max_delay_ms / 1000)

    status = "timed_out" if timed_out else "failed"
    await record(
        step.id, StepResult(status=status, error=str(last_error), attempts=retry.max_attempts)
    )
    raise StepExecutionError(step.id, last_error)
