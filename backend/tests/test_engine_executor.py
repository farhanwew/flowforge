"""Executor tests against fake in-memory steps — no DB, no network. Proves
retry/backoff, timeouts (including the timeout-during-retry interleaving),
dependency-driven scheduling, conditional skip propagation, and the
cancel-siblings-on-failure policy, all deterministically."""

import asyncio
import time

import pytest

from app.engine.exceptions import WorkflowTimeoutError
from app.engine.executor import execute_dag
from app.engine.schema import DAGDefinition


def _dag(steps: list[dict], timeout_ms: int = 60000) -> DAGDefinition:
    return DAGDefinition.model_validate({"name": "test", "timeout_ms": timeout_ms, "steps": steps})


async def test_dependency_driven_not_level_barriered() -> None:
    """a (slow, 200ms) and b (fast, 10ms) both start immediately (no deps).
    c depends only on b. c must start as soon as b finishes, NOT wait for a
    — proving there's no level barrier."""
    events: list[tuple[str, float]] = []
    start = time.monotonic()

    async def fake_run(step, context):
        if step.id == "a":
            await asyncio.sleep(0.2)
        elif step.id == "b":
            await asyncio.sleep(0.01)
        events.append((step.id, time.monotonic() - start))
        return {}

    dag = _dag(
        [
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
            {"id": "b", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
            {"id": "c", "type": "delay", "depends_on": ["b"], "config": {"duration_ms": 1}},
        ]
    )
    results = await execute_dag(dag, run_step=fake_run)

    assert all(r.status == "succeeded" for r in results.values())
    c_time = next(t for sid, t in events if sid == "c")
    a_time = next(t for sid, t in events if sid == "a")
    # c (which only waits on fast b) must finish well before slow a does —
    # if execution were level-barriered, c would be stuck in the same level
    # as a and finish around the same time.
    assert c_time < a_time


async def test_retry_with_exponential_backoff() -> None:
    attempts: list[float] = []
    start = time.monotonic()

    async def flaky_then_succeeds(step, context):
        attempts.append(time.monotonic() - start)
        if len(attempts) < 3:
            raise ValueError("transient failure")
        return {"ok": True}

    dag = _dag(
        [
            {
                "id": "a",
                "type": "delay",
                "depends_on": [],
                "config": {"duration_ms": 1},
                "retry": {
                    "max_attempts": 3,
                    "backoff": "exponential",
                    "initial_delay_ms": 50,
                    "max_delay_ms": 1000,
                },
            }
        ]
    )
    results = await execute_dag(dag, run_step=flaky_then_succeeds)

    assert results["a"].status == "succeeded"
    assert results["a"].attempts == 3
    assert len(attempts) == 3
    # second delay should be roughly double the first (exponential).
    gap1 = attempts[1] - attempts[0]
    gap2 = attempts[2] - attempts[1]
    assert gap2 > gap1 * 1.5


async def test_step_exhausts_retries_and_fails() -> None:
    async def always_fails(step, context):
        raise ValueError("nope")

    dag = _dag(
        [
            {
                "id": "a",
                "type": "delay",
                "depends_on": [],
                "config": {"duration_ms": 1},
                "retry": {"max_attempts": 2, "initial_delay_ms": 1, "max_delay_ms": 5},
            }
        ]
    )
    results = await execute_dag(dag, run_step=always_fails)
    assert results["a"].status == "failed"
    assert results["a"].attempts == 2


async def test_step_timeout() -> None:
    async def hangs_forever(step, context):
        await asyncio.sleep(10)

    dag = _dag(
        [
            {
                "id": "a",
                "type": "delay",
                "depends_on": [],
                "config": {"duration_ms": 1},
                "timeout_ms": 50,
                "retry": {"max_attempts": 1},
            }
        ]
    )
    results = await execute_dag(dag, run_step=hangs_forever)
    assert results["a"].status == "timed_out"


async def test_timeout_during_retry_backoff_sleep() -> None:
    """The global workflow timeout fires while a step is mid-backoff sleep
    (not mid-execution) — cancellation must propagate cleanly, the run ends
    via WorkflowTimeoutError, and no exception leaks out uncaught."""

    async def always_fails_fast(step, context):
        raise ValueError("fails immediately, retry sleep is where we get stuck")

    dag = _dag(
        [
            {
                "id": "a",
                "type": "delay",
                "depends_on": [],
                "config": {"duration_ms": 1},
                "retry": {
                    "max_attempts": 5,
                    "initial_delay_ms": 5000,  # long backoff — global timeout hits first
                    "max_delay_ms": 5000,
                },
            }
        ],
        timeout_ms=100,
    )
    with pytest.raises(WorkflowTimeoutError):
        await execute_dag(dag, run_step=always_fails_fast)


async def test_conditional_skip_propagation() -> None:
    async def fake_run(step, context):
        if step.type == "conditional":
            return {"branch": "if_true", "value": True}
        return {"ran": True}

    dag = _dag(
        [
            {"id": "gate", "type": "conditional", "depends_on": [],
             "config": {"expression": "True", "if_true": ["yes"], "if_false": ["no"]}},
            {"id": "yes", "type": "delay", "depends_on": ["gate"], "config": {"duration_ms": 1}},
            {"id": "no", "type": "delay", "depends_on": ["gate"], "config": {"duration_ms": 1}},
        ]
    )
    results = await execute_dag(dag, run_step=fake_run)

    assert results["gate"].status == "succeeded"
    assert results["yes"].status == "succeeded"
    assert results["no"].status == "skipped"


async def test_failure_cancels_unrelated_sibling() -> None:
    """a fails immediately; b is an unrelated (no shared deps) slow step.
    Cancel-siblings-on-failure policy: b must be cancelled/skipped, not run
    to completion, even though it has nothing to do with a."""
    b_completed = False

    async def fake_run(step, context):
        nonlocal b_completed
        if step.id == "a":
            raise ValueError("boom")
        if step.id == "b":
            await asyncio.sleep(1)  # would complete if not cancelled
            b_completed = True
        return {}

    dag = _dag(
        [
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1},
             "retry": {"max_attempts": 1}},
            {"id": "b", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
        ]
    )
    results = await execute_dag(dag, run_step=fake_run)

    assert results["a"].status == "failed"
    assert results["b"].status == "skipped"
    assert not b_completed
