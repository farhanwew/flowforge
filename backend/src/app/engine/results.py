from dataclasses import dataclass
from typing import Literal

StepResultStatus = Literal["succeeded", "failed", "skipped", "timed_out"]


@dataclass
class StepResult:
    status: StepResultStatus
    output: dict | None = None
    error: str | None = None
    attempts: int = 0
