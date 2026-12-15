"""Concrete step-type handlers. Each is `async def (step, context) -> dict`
returning JSON-serializable output stored in run_steps.output."""

import asyncio
import ipaddress
import json
import socket
import sys
import time
from urllib.parse import urlparse

from app.engine.expressions import evaluate_expression
from app.engine.schema import StepDefinition

_ALLOWED_SCHEMES = {"http", "https"}
_IS_PYODIDE = sys.platform == "emscripten"
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}


def _is_allowed_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost") or host.endswith(".internal"):
        return False

    # Check literal IP addresses first (works identically in Pyodide & CPython).
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
    except ValueError:
        pass

    # In Cloudflare Workers (Pyodide), Workers fetch() already enforces egress
    # restrictions and socket.getaddrinfo isn't backed by host DNS. On CPython,
    # resolve DNS to guard against private/loopback/link-local targets.
    if _IS_PYODIDE:
        return True

    try:
        addr_info = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for _family, _, _, _, sockaddr in addr_info:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    return True


async def _workers_fetch_http(
    method: str, url: str, headers: dict[str, str], body: dict | None
) -> tuple[int, str, bytes, str]:
    from workers import fetch as cf_fetch  # noqa: PLC0415

    req_headers = dict(headers)
    opts: dict[str, object] = {"method": method}
    if body is not None:
        req_headers.setdefault("content-type", "application/json")
        opts["body"] = json.dumps(body)
    if req_headers:
        opts["headers"] = req_headers

    resp = await cf_fetch(url, **opts)
    raw_bytes = await resp.bytes()
    content_type = resp.headers.get("content-type") or ""
    text = raw_bytes.decode("utf-8", errors="replace")
    return int(resp.status), content_type, raw_bytes, text


async def run_http(step: StepDefinition, context: dict) -> dict:
    cfg = step.typed_config()
    if not _is_allowed_url(cfg.url):
        raise ValueError(f"URL not allowed (SSRF guard): {cfg.url}")
    start = time.monotonic()

    if _IS_PYODIDE:
        status_code, content_type, raw_bytes, text = await _workers_fetch_http(
            cfg.method, cfg.url, cfg.headers, cfg.body
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        try:
            parsed_body: object = json.loads(text)
        except ValueError:
            parsed_body = text[:4000]
        return {
            "status_code": status_code,
            "body": parsed_body,
            "duration_ms": duration_ms,
            "content_type": content_type,
            "response_size": len(raw_bytes),
        }

    import httpx  # noqa: PLC0415 — CPython-only fallback; Workers uses workers.fetch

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


def _safe_json(resp) -> object:
    try:
        return resp.json()
    except ValueError:
        return resp.text[:4000]


async def run_delay(step: StepDefinition, context: dict) -> dict:
    cfg = step.typed_config()
    start = time.monotonic()
    await asyncio.sleep(cfg.duration_ms / 1000)
    duration_ms = int((time.monotonic() - start) * 1000)
    return {"duration_ms": duration_ms}


TRIGGER_CONTEXT_KEY = "__trigger__"


def _build_expr_context(context: dict) -> tuple[dict, dict | None]:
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
