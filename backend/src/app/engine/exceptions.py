class DAGValidationError(Exception):
    """Raised by parse_and_validate for any malformed DAG — bad JSON, unknown
    step type, duplicate id, reference to a missing id, or a cycle. Always
    carries a human-readable reason; never lets an invalid DAG reach the
    executor."""


class StepExecutionError(Exception):
    """A step failed after exhausting retries. Carries the step_key and the
    underlying cause so the run/run_step error columns are populated
    meaningfully."""

    def __init__(self, step_key: str, cause: Exception):
        self.step_key = step_key
        self.cause = cause
        super().__init__(f"step '{step_key}' failed: {cause}")


class WorkflowTimeoutError(Exception):
    """The global workflow timeout fired. Distinct from a step timeout so the
    run can be marked `timed_out` rather than `failed`."""
