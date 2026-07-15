"""Topological sort — validates the DAG is acyclic and gives a deterministic
execution order for tests. Actual execution (executor.py) is
dependency-driven, not level-barriered — see Prompts/02-dag-engine.md for why
level-based `gather` per level was rejected. This module's job is validation
(cycle detection) and producing one canonical ordering, not scheduling."""

from app.engine.exceptions import DAGValidationError
from app.engine.schema import DAGDefinition


def topological_order(dag: DAGDefinition) -> list[str]:
    """Kahn's algorithm. Ties broken by step id (sorted) for a deterministic
    result — same DAG always produces the same order, which is what makes
    the ordering test meaningful rather than flaky."""
    steps_by_id = {step.id: step for step in dag.steps}
    in_degree = {step.id: 0 for step in dag.steps}
    dependents: dict[str, list[str]] = {step.id: [] for step in dag.steps}

    for step in dag.steps:
        for dep_id in step.depends_on:
            if dep_id not in steps_by_id:
                raise DAGValidationError(
                    f"step '{step.id}' depends on unknown step '{dep_id}'"
                )
            in_degree[step.id] += 1
            dependents[dep_id].append(step.id)

    ready = sorted(step_id for step_id, deg in in_degree.items() if deg == 0)
    order: list[str] = []

    while ready:
        ready.sort()
        current = ready.pop(0)
        order.append(current)
        for dependent_id in dependents[current]:
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                ready.append(dependent_id)

    if len(order) != len(dag.steps):
        remaining = sorted(set(steps_by_id) - set(order))
        raise DAGValidationError(
            f"cycle detected involving step(s): {', '.join(remaining)}"
        )

    return order
