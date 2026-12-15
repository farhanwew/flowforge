"""parse_and_validate: the single entrypoint that must run before any DAG
reaches the executor. Rejects malformed JSON, unknown step types, duplicate
ids, references to missing ids, cycles, and per-type config mismatches."""

from pydantic import ValidationError

from app.engine.exceptions import DAGValidationError
from app.engine.schema import DAGDefinition
from app.engine.toposort import topological_order


def parse_and_validate(raw: dict) -> DAGDefinition:
    try:
        dag = DAGDefinition.model_validate(raw)
    except ValidationError as e:
        raise DAGValidationError(_summarize(e)) from e

    # Raises on missing references or cycles.
    topological_order(dag)

    # Validate each step's config against its type-specific schema (e.g. a
    # "delay" step's config must have duration_ms, not an http url).
    steps_by_id = {s.id: s for s in dag.steps}
    for step in dag.steps:
        try:
            typed = step.typed_config()
        except ValidationError as e:
            raise DAGValidationError(
                f"step '{step.id}' ({step.type}): invalid config — {_summarize(e)}"
            ) from e

        if step.type == "conditional":
            # A branch target must formally depend on this conditional, or the
            # dependency-driven scheduler has no reason to wait for the
            # conditional's outcome before starting it.
            for target_id in [*typed.if_true, *typed.if_false]:
                if target_id not in steps_by_id:
                    raise DAGValidationError(
                        f"conditional '{step.id}' branches to unknown step '{target_id}'"
                    )
                if step.id not in steps_by_id[target_id].depends_on:
                    raise DAGValidationError(
                        f"step '{target_id}' is a branch target of conditional '{step.id}' "
                        f"but does not declare depends_on: ['{step.id}']"
                    )

    return dag


def _summarize(e: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()
    )
