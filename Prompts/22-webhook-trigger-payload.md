# 22 — Webhook Trigger Payload, Sandbox Module Fix & Post-Launch Hardening

**Branch:** `main` (directly — live-testing/hardening pass after PR #18, no dedicated branch)
**Depends on:** 02 (DAG engine), 05 (triggers), 13 (built-in modules)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## What

A cluster of fixes and one feature, all surfaced by driving the actual running app (real
GitHub webhook deliveries, rapid browser refreshing, live DAG runs) rather than only reading
code:

1. **Webhook trigger payload threading** — the raw JSON body of whatever triggered a run
   (webhook only, today) is now available to `script`/`conditional` expressions as a
   top-level `trigger` name, separate from `steps`.
2. **`simpleeval` module sandbox fix** — every built-in module (`json`, `datetime`, `math`,
   `re`, `random`) promised by prompt 13 was silently broken; fixed via `ModuleWrapper`.
3. **Execution-log display order** flipped to chronological (oldest-first), matching CI/CD
   log conventions instead of the keyset-pagination cursor order the query needs internally.
4. **Response-preview click-to-copy** on run logs (no icon button — plain click, per explicit
   feedback).
5. **AI prompt hardening** — the NL->DAG system prompt now documents `trigger`, states
   explicitly what the sandbox forbids (`import`/`lambda`/`def`/loops/etc.), and adds a
   defensive-`.get()` few-shot example.
6. **CI fix** — `docker-publish.yml`'s GHA runner needs `docker/setup-buildx-action@v3`
   before `build-push-action`, or `cache-to: type=gha` fails ("Cache export is not supported
   for the docker driver" — the default `docker` buildx driver can't do it).

## Why

**Trigger payload (1):** proven missing via a live test — a `script` step doing
`json.dumps(steps)` on a webhook-triggered run showed `{}`; `enqueue_run` never stored the
webhook's request body anywhere, so no step could ever see what triggered it. A workflow
author writing "summarize the pushed commit" had no data to read from.

**Module sandbox (2):** `evaluate_expression` injected raw `json`/`datetime`/`math`/`re`/
`random` module objects into `simpleeval`'s `names`. `simpleeval`'s own
`_check_disallowed_items` rejects any bare `types.ModuleType` reference an expression
touches — not just disallowed method calls — so prompt 13's entire feature never worked,
even for something as basic as `json.dumps(...)`. Confirmed by reading `simpleeval`'s
installed source directly rather than guessing.

**Log order (3):** the backend query is (and must stay) `ORDER BY ts DESC` for keyset-cursor
correctness, but rendering that order as-is put `Workflow started` at the bottom of the
panel and `Workflow succeeded` at the top — backwards from how CI/CD single-run traces
conventionally read. Fixed as a display-only `.reverse()` in the frontend; the query and
pagination cursor logic are untouched.

**AI prompt hardening (5):** the same live-webhook testing exposed a real gap in the NL->DAG
system prompt — it never told the model `trigger` exists, so it had no way to generate a
webhook-aware DAG even though the engine now supports one. It also never told the model what
the sandbox forbids, risking generated expressions (e.g. an LLM instinctively reaching for
`import re`) that would fail validation downstream.

**CI fix (6):** a real `docker-publish.yml` run failed in GHA with "Cache export is not
supported for the docker driver" — the default runner buildx driver can't do
`cache-to: type=gha`; needs the `docker-container` driver via `setup-buildx-action`.

## Decisions (locked)

1. **`trigger` is a separate top-level name, not nested under `steps`** — it isn't a step's
   output, and nesting it would make `steps.<id>` collide with a synthetic non-step entry.
   Threaded via a reserved key `TRIGGER_CONTEXT_KEY = "__trigger__"` smuggled through the
   same `context: dict[str, StepResult]` `execute_dag`/`run_step` already pass around,
   specifically to avoid changing `run_step`'s `(step, context) -> dict` Callable signature
   (multiple test fakes in `tests/test_engine_executor.py` implement that exact shape).
2. **`trigger` defaults to `{}`, never `None`**, inside `evaluate_expression` — so
   `trigger["x"]` on a manual/schedule-triggered run (no payload) fails with an ordinary
   KeyError-turned-`ExpressionError`, not an unrelated `NoneType is not subscriptable`.
3. **Best-effort JSON parse of the webhook body** — `webhooks_router.py` never rejects a
   webhook delivery because its body isn't valid JSON; a parse failure just leaves
   `trigger_payload = None` (falls back to `{}` for expressions) rather than 400ing a
   legitimate but oddly-shaped delivery.
4. **`ModuleWrapper`, not the raw module** — `simpleeval`'s documented opt-in for exposing a
   real module: attribute access still routes through it (blocks private/dunder names and
   its own disallow-list), so `json.dumps(...)` now actually works, verified private-attr
   access (`json.__class__`) is still correctly blocked.
5. **Log reordering is display-only** — no backend change. `ORDER BY ts DESC, id DESC`
   stays exactly as-is (required for the keyset cursor); `RunLogsSheet.tsx` reverses the
   already-fetched page purely for rendering.

## Data model

New column, migration `0009_run_trigger_payload`:

```sql
ALTER TABLE runs ADD COLUMN trigger_payload JSONB NULL;
```

Populated only for webhook-triggered runs; `NULL` for manual/cron runs.

## Call chain (trigger payload)

```
webhooks_router.py (parses body)
  -> enqueue_run(..., trigger_payload=...)      [app/workflows/enqueue.py]
  -> runs.trigger_payload column                 [app/models/run.py]
  -> runner.py: _load_run_and_dag reads it back
  -> execute_dag(..., initial_context={TRIGGER_CONTEXT_KEY: StepResult(...)})
  -> steps.py: _build_expr_context() splits it back out of `context`
  -> evaluate_expression(expr, expr_context, trigger=trigger_payload)
```

## Verification

- New unit tests: `tests/test_engine_expressions.py` (8 tests — `steps` access, `len()`, all
  five built-in modules including the exact regression case `json.dumps(steps)`, and that
  `ModuleWrapper`'s private-attribute guard still holds).
- Live: real GitHub webhook deliveries (`ping` and `push` events) against a DAG using
  `trigger.get(...)` defensive chains — confirmed both event shapes execute without
  crashing, `ping`'s missing `head_commit`/`ref` correctly fall back to defaults instead of
  KeyError-ing.
- Full backend suite (`uv run pytest -q`) green after each change; `docker compose build` +
  manual smoke test after the module-sandbox fix specifically (curl against a running
  `script` step using `json.dumps`, before/after comparison).
