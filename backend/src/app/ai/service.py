"""The validate-and-repair loop: reason -> generate -> parse_and_validate."""

from app.ai.provider import DagProvider, ProviderError
from app.config import get_settings
from app.engine.exceptions import DAGValidationError
from app.engine.schema import DAGDefinition
from app.engine.validator import parse_and_validate


class AIProviderFailedError(Exception):
    """Provider-side failure — maps to 502 at the router."""


class DagGenerationExhaustedError(Exception):
    """Validation never passed within the repair budget — maps to 422."""


async def generate_and_validate(
    description: str, provider: DagProvider, reasoning: str | None = None
) -> tuple[DAGDefinition, str | None]:
    cfg = get_settings()
    if reasoning is None and cfg.ai_enable_reasoning:
        try:
            reasoning = await provider.reason(description)
        except ProviderError as e:
            raise AIProviderFailedError(str(e)) from e

    repair_feedback: str | None = None
    last_error: str = ""

    for _ in range(cfg.ai_max_repair_attempts + 1):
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
        f"could not generate a valid workflow after {cfg.ai_max_repair_attempts + 1} "
        f"attempts: {last_error}"
    )
