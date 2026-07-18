"""Concrete step-type handlers. Each is `async def (step, context) -> dict`
returning JSON-serializable output stored in run_steps.output. context maps
prior step ids to their StepResult (executor.py), exposed to expressions as
`steps.<id>.output`.

The single entrypoint `run_step` dispatches on step.type — this is the
default StepRunner the worker uses; tests inject a fake one instead (see
Prompts/02-dag-engine.md's build sequencing) so retry/timeout/scheduling
logic is provable without real network calls."""

import asyncio
import ipaddress
import socket
import time
from urllib.parse import urlparse

import httpx

from app.engine.expressions import evaluate_expression
from app.engine.schema import StepDefinition

# Blunt SSRF mitigation: only allow http(s), and refuse to resolve to
# loopback/link-local/private ranges (blocks e.g. cloud metadata endpoints
# at 169.254.169.254). Not exhaustive (DNS rebinding, redirects to internal
# hosts post-connect are out of scope for this MVP) — documented as the
# scale-path hardening item, same spirit as branch 02's RCE-scoping decision.
_ALLOWED_SCHEMES = {"http", "https"}


def _is_allowed_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES or not parsed.hostname:
        return False
    try:
        addr_info = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        return False
    for _family, _, _, _, sockaddr in addr_info:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    return True


async def run_http(step: StepDefinition, context: dict) -> dict:
    cfg = step.typed_config()
    if not _is_allowed_url(cfg.url):
        raise ValueError(f"URL not allowed (SSRF guard): {cfg.url}")
    start = time.monotonic()
    async with httpx.AsyncClient() as client:
        resp = await client.request(cfg.method, cfg.url, headers=cfg.headers, json=cfg.body)
    duration_ms = int((time.monotonic() - start) * 1000)
    return {
        "status_code": resp.status_code,
        "body": _safe_json(resp),
        "duration_ms": duration_ms,
        "content_type": resp.headers.get("content-type", ""),
        "response_size": len(resp.content),
    }


def _safe_json(resp: httpx.Response) -> object:
    try:
        return resp.json()
    except ValueError:
        return resp.text[:4000]  # bound the stored output size


async def run_delay(step: StepDefinition, context: dict) -> dict:
    cfg = step.typed_config()
    start = time.monotonic()
    await asyncio.sleep(cfg.duration_ms / 1000)
    duration_ms = int((time.monotonic() - start) * 1000)
    return {"duration_ms": duration_ms}


# Reserved id executor.py seeds `context` with (via execute_dag's
# initial_context) to carry the run's trigger payload alongside real step
# results, without changing run_step's (step, context) signature -- see
# _build_expr_context below and Prompts/22-webhook-trigger-payload.md. Not
# a real step id (never appears in a DAG's own `steps` list), so it can't
# collide with anything a workflow author writes.
TRIGGER_CONTEXT_KEY = "__trigger__"


def _build_expr_context(context: dict) -> tuple[dict, dict | None]:
    """Splits the reserved trigger-payload entry (if present) out of
    `context` -- everything else becomes `steps.<id>.output` as before;
    the trigger entry becomes a separate `trigger` name in the evaluator
    instead (see evaluate_expression), since it isn't a step's output."""
    expr_context = {
        sid: {"output": result.output}
        for sid, result in context.items()
        if sid != TRIGGER_CONTEXT_KEY
    }
    trigger_result = context.get(TRIGGER_CONTEXT_KEY)
    trigger_payload = trigger_result.output if trigger_result else None
    return expr_context, trigger_payload


async def run_conditional(step: StepDefinition, context: "dict[str, object]") -> dict:
    cfg = step.typed_config()
    expr_context, trigger_payload = _build_expr_context(context)
    result = evaluate_expression(cfg.expression, expr_context, trigger=trigger_payload)
    branch = "if_true" if result else "if_false"
    return {"branch": branch, "value": bool(result)}


async def run_script(step: StepDefinition, context: dict) -> dict:
    cfg = step.typed_config()
    expr_context, trigger_payload = _build_expr_context(context)
    result = evaluate_expression(cfg.expression, expr_context, trigger=trigger_payload)
    return {"result": result}


_HANDLERS = {
    "http": run_http,
    "delay": run_delay,
    "conditional": run_conditional,
    "script": run_script,
}


async def run_step(step: StepDefinition, context: dict) -> dict:
    return await _HANDLERS[step.type](step, context)
