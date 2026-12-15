"""OpenAI-compatible DAG provider using direct HTTP requests (zero openai SDK
bloat so the Cloudflare Python Worker bundle stays small and boots fast)."""

import json
import sys
from collections.abc import AsyncGenerator
from typing import Any, Protocol

from app.ai.prompts import EMIT_DAG_TOOL, REASONING_SYSTEM_PROMPT, SYSTEM_PROMPT, build_messages
from app.config import get_settings

_IS_PYODIDE = sys.platform == "emscripten"


class ProviderError(Exception):
    """Raised on any provider-side failure (timeout, rate limit, malformed
    response) — the router maps this to 502."""


class DagProvider(Protocol):
    async def reason(self, description: str) -> str: ...

    async def reason_stream(self, description: str) -> AsyncGenerator[str, None]: ...

    async def generate(
        self,
        description: str,
        repair_feedback: str | None = None,
        reasoning: str | None = None,
    ) -> dict: ...


class OpenAICompatibleDagProvider:
    def _auth_headers_and_url(self) -> tuple[str, dict[str, str], float]:
        cfg = get_settings()
        if not cfg.ai_api_key:
            raise ProviderError("AI_API_KEY is not configured")
        url = cfg.ai_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {cfg.ai_api_key}",
            "Content-Type": "application/json",
        }
        return url, headers, float(cfg.ai_timeout_seconds)

    async def _post_json(self, payload: dict[str, Any]) -> dict[str, Any]:
        url, headers, timeout = self._auth_headers_and_url()
        if _IS_PYODIDE:
            from workers import fetch as cf_fetch  # noqa: PLC0415

            resp = await cf_fetch(
                url,
                method="POST",
                headers=headers,
                body=json.dumps(payload),
            )
            text = await resp.text()
            if int(resp.status) >= 400:
                raise ProviderError(f"provider returned HTTP {resp.status}: {text[:300]}")
            try:
                return json.loads(text)
            except json.JSONDecodeError as e:
                raise ProviderError(f"provider returned invalid JSON: {e}") from e

        import httpx  # noqa: PLC0415 — CPython-only fallback; Workers uses workers.fetch

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"provider returned HTTP {resp.status_code}: {resp.text[:300]}")
            return resp.json()
        except httpx.HTTPError as e:
            raise ProviderError(f"provider request failed: {e}") from e
        except ValueError as e:
            raise ProviderError(f"provider returned invalid JSON: {e}") from e

    async def reason(self, description: str) -> str:
        cfg = get_settings()
        data = await self._post_json(
            {
                "model": cfg.ai_model,
                "temperature": 0,
                "max_tokens": 2048,
                "messages": [
                    {"role": "system", "content": REASONING_SYSTEM_PROMPT},
                    {"role": "user", "content": description},
                ],
            }
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"malformed reasoning response: {e}") from e
        if not content:
            raise ProviderError("provider returned empty reasoning")
        return content

    async def reason_stream(self, description: str) -> AsyncGenerator[str, None]:
        cfg = get_settings()
        url, headers, timeout = self._auth_headers_and_url()
        payload = {
            "model": cfg.ai_model,
            "temperature": 0,
            "max_tokens": 2048,
            "messages": [
                {"role": "system", "content": REASONING_SYSTEM_PROMPT},
                {"role": "user", "content": description},
            ],
            "stream": True,
        }

        if _IS_PYODIDE:
            from workers import fetch as cf_fetch  # noqa: PLC0415

            resp = await cf_fetch(
                url,
                method="POST",
                headers=headers,
                body=json.dumps(payload),
            )
            if int(resp.status) >= 400:
                text = await resp.text()
                raise ProviderError(f"reasoning stream failed ({resp.status}): {text[:300]}")
            buf = ""
            async for chunk in resp.body:
                buf += chunk.to_bytes().decode("utf-8", errors="replace")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    token = _extract_sse_delta(line)
                    if token:
                        yield token
            if buf:
                token = _extract_sse_delta(buf)
                if token:
                    yield token
            return

        import httpx  # noqa: PLC0415 — CPython-only fallback; Workers uses workers.fetch

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        raise ProviderError(
                            f"reasoning stream failed ({resp.status_code}): {body.decode()[:300]}"
                        )
                    async for line in resp.aiter_lines():
                        token = _extract_sse_delta(line)
                        if token:
                            yield token
        except httpx.HTTPError as e:
            raise ProviderError(f"reasoning stream failed: {e}") from e

    async def generate(
        self,
        description: str,
        repair_feedback: str | None = None,
        reasoning: str | None = None,
    ) -> dict:
        cfg = get_settings()
        data = await self._post_json(
            {
                "model": cfg.ai_model,
                "temperature": 0,
                "max_tokens": 4096,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    *build_messages(description, repair_feedback, reasoning),
                ],
                "tools": [EMIT_DAG_TOOL],
                "tool_choice": {"type": "function", "function": {"name": "emit_dag"}},
            }
        )
        try:
            message = data["choices"][0]["message"]
            tool_calls = message.get("tool_calls")
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"malformed provider response: {e}") from e

        if not tool_calls:
            raise ProviderError("provider did not return an emit_dag tool call")

        call = tool_calls[0]
        fn = call.get("function") or {}
        if fn.get("name") != "emit_dag":
            raise ProviderError(f"provider called unexpected tool '{fn.get('name')}'")

        try:
            return json.loads(fn["arguments"])
        except (KeyError, json.JSONDecodeError, TypeError) as e:
            raise ProviderError(f"provider returned malformed tool arguments: {e}") from e


def _extract_sse_delta(line: str) -> str | None:
    line = line.strip()
    if not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw or raw == "[DONE]":
        return None
    try:
        parsed = json.loads(raw)
        return parsed["choices"][0]["delta"].get("content") or None
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def get_dag_provider() -> DagProvider:
    return OpenAICompatibleDagProvider()
