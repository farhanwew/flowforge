"""The validate-and-repair loop: generate -> parse_and_validate (the exact
branch-02 guard, reused verbatim, not reimplemented) -> on failure, feed the
validation error back to the model and retry, up to a bounded number of
attempts -- see Prompts/07-ai-feature.md "Decisions (locked)". Never
returns anything that hasn't passed the real validator."""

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


async def generate_and_validate(description: str, provider: DagProvider) -> DAGDefinition:
    repair_feedback: str | None = None
    last_error: str = ""

    # +1: the first attempt isn't a "repair", so max_repair_attempts=2 means
    # up to 3 total calls to the model (1 initial + 2 repairs).
    for _ in range(settings.ai_max_repair_attempts + 1):
        try:
            raw = await provider.generate(description, repair_feedback)
        except ProviderError as e:
            raise AIProviderFailedError(str(e)) from e

        try:
            return parse_and_validate(raw)
        except DAGValidationError as e:
            last_error = str(e)
            repair_feedback = last_error

    raise DagGenerationExhaustedError(
        f"could not generate a valid workflow after {settings.ai_max_repair_attempts + 1} "
        f"attempts: {last_error}"
    )
