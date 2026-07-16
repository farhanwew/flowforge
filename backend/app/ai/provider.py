"""The provider seam: an abstract DagProvider so CI and unit tests run
against a mock (deterministic, free, no live-API flakiness -- see
Prompts/07-ai-feature.md "tests required"), while the real endpoint uses
OpenAICompatibleDagProvider. FastAPI's dependency-injection override
mechanism swaps this per-test; nothing about the router or the service
layer knows which one it's talking to.

Calls via the `openai` SDK pointed at an OpenAI-compatible gateway
(OpenRouter by default -- see settings.ai_base_url) rather than a
provider-native SDK. The underlying model is still Anthropic Claude per
ADR 0003; only the transport/calling convention changed, so it can be
swapped to a different OpenAI-compatible endpoint via config alone."""

import json
from typing import Protocol

import openai

from app.ai.prompts import EMIT_DAG_TOOL, SYSTEM_PROMPT, build_messages
from app.config import settings


class ProviderError(Exception):
    """Raised on any provider-side failure (timeout, rate limit, malformed
    response) -- the router catches this and degrades to a clean 502,
    never a hang or a 500 traceback. See edge case 3."""


class DagProvider(Protocol):
    async def generate(self, description: str, repair_feedback: str | None = None) -> dict: ...


class OpenAICompatibleDagProvider:
    """Lazily creates its client on first use, not at import/construction
    time -- so importing this module (e.g. via app.main) never requires
    AI_API_KEY to be set, only actually calling generate() does."""

    def __init__(self) -> None:
        self._client: openai.AsyncOpenAI | None = None

    def _get_client(self) -> openai.AsyncOpenAI:
        if self._client is None:
            if not settings.ai_api_key:
                raise ProviderError("AI_API_KEY is not configured")
            self._client = openai.AsyncOpenAI(
                api_key=settings.ai_api_key, base_url=settings.ai_base_url
            )
        return self._client

    async def generate(self, description: str, repair_feedback: str | None = None) -> dict:
        client = self._get_client()
        try:
            response = await client.chat.completions.create(
                model=settings.ai_model,
                temperature=0,  # determinism for structural consistency
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    *build_messages(description, repair_feedback),
                ],
                tools=[EMIT_DAG_TOOL],
                tool_choice={"type": "function", "function": {"name": "emit_dag"}},
            )
        except openai.APIError as e:
            raise ProviderError(f"provider request failed: {e}") from e

        message = response.choices[0].message
        if not message.tool_calls:
            raise ProviderError("provider did not return an emit_dag tool call")

        call = message.tool_calls[0]
        if call.function.name != "emit_dag":
            raise ProviderError(f"provider called unexpected tool '{call.function.name}'")

        try:
            return json.loads(call.function.arguments)
        except json.JSONDecodeError as e:
            raise ProviderError(f"provider returned malformed tool arguments: {e}") from e


def get_dag_provider() -> DagProvider:
    return OpenAICompatibleDagProvider()
