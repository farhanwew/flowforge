"""The validate-and-repair loop: reason -> generate -> parse_and_validate
(the exact branch-02 guard, reused verbatim, not reimplemented) -> on
failure, feed the validation error back to the model and retry, up to a
bounded number of attempts -- see Prompts/07-ai-feature.md "Decisions
(locked)". Never returns anything that hasn't passed the real validator.

When ai_enable_reasoning is True (default), the flow is two-step:
1. reason(description) -> reasoning text (visible to user as "Thinking...")
2. generate(description, reasoning=reasoning) -> tool call -> DAG

When disabled, skips step 1 and falls back to single-call generation."""

from app.ai.provider import DagProvider, ProviderError
from app.config import settings
from app.engine.exceptions import DAGValidationError
from app.engine.schema import DAGDefinition
from app.engine.validator import parse_and_validate


class AIProviderFailedError(Exception):
    """The provider call itself failed (timeout, rate limit, malformed
    response) -- an infrastructure problem, not a bad description. Maps to
    502 at the router; retrying the identical broken call wouldn't help, so
    this is raised immediately rather than counted against repair
    attempts. See edge case 3."""


class DagGenerationExhaustedError(Exception):
    """The provider responded every time, but the output never passed
    parse_and_validate even after the repair budget. Maps to 422 -- this is
    "your description couldn't be turned into a valid workflow", not a
    server problem. Carries the last validation error as the user-facing
    reason."""


async def generate_and_validate(
    description: str, provider: DagProvider, reasoning: str | None = None
) -> tuple[DAGDefinition, str | None]:
    if reasoning is None and settings.ai_enable_reasoning:
        try:
            reasoning = await provider.reason(description)
        except ProviderError as e:
            raise AIProviderFailedError(str(e)) from e

    repair_feedback: str | None = None
    last_error: str = ""

    for _ in range(settings.ai_max_repair_attempts + 1):
        try:
            raw = await provider.generate(
                description, repair_feedback=repair_feedback, reasoning=reasoning
            )
        except ProviderError as e:
            raise AIProviderFailedError(str(e)) from e

        try:
            dag = parse_and_validate(raw)
            return dag, reasoning
        except DAGValidationError as e:
            last_error = str(e)
            repair_feedback = last_error

    raise DagGenerationExhaustedError(
        f"could not generate a valid workflow after {settings.ai_max_repair_attempts + 1} "
        f"attempts: {last_error}"
    )
