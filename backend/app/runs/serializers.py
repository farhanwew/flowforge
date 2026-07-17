from app.models import ExecutionLog, RunStep
from app.runs.schemas import ExecutionLogOut, RunStepOut


def run_step_out(s: RunStep) -> RunStepOut:
    return RunStepOut(
        id=str(s.id),
        step_key=s.step_key,
        type=s.type.value,
        status=s.status.value,
        attempts=s.attempts,
        started_at=s.started_at,
        finished_at=s.finished_at,
        output=s.output,
        error=s.error,
    )


def execution_log_out(log: ExecutionLog) -> ExecutionLogOut:
    return ExecutionLogOut(
        id=str(log.id),
        ts=log.ts,
        step_key=log.step_key,
        level=log.level.value,
        message=log.message,
        metadata=log.log_metadata,
    )
