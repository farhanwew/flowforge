# AI Feature: Natural-Language → DAG Builder

Section G. A plain-English description becomes a **valid** DAG via an LLM, gated by the
same DAG validator the engine already uses (`app/engine/validator.py`) — no unvalidated DAG
is ever persisted. See [ADR 0003](./adr/0003-ai-feature.md) for why this feature (over
failure analysis / smart scheduling) and its addendum for the calling-convention decision
below.

## Endpoint

`POST /api/ai/generate-dag { description }` — Editor+, tenant-scoped, rate-limited (reuses
the branch 04 token-bucket limiter). Returns a validated draft `dag_definition`; nothing is
persisted here — saving is a separate call to the existing `POST /workflows` (branch 04).

## Provider: OpenAI-compatible transport, Anthropic model

Called via the `openai` Python SDK pointed at an OpenAI-compatible gateway (OpenRouter,
`https://openrouter.ai/api/v1`, model `anthropic/claude-sonnet-4.5` by default — see
`AI_BASE_URL`/`AI_MODEL`/`AI_API_KEY` in `.env.example`), using OpenAI-style function
calling rather than a provider-native SDK. The model choice (Claude) is unchanged from ADR
0003; only the transport changed, so the underlying model is swappable via config, not code.
See `app/ai/provider.py`.

`DagProvider` is a `Protocol` — the router and the generate-and-validate loop
(`app/ai/service.py`) depend on the interface, never the concrete
`OpenAICompatibleDagProvider`, so tests swap in a mock via
`app.dependency_overrides[get_dag_provider]`. No live API call happens in CI.

## Prompt engineering approach

- **System prompt** (`app/ai/prompts.py`) states the exact DAG JSON shape, the four step
  types and their per-type config, and the hard rules (unique ids, `depends_on` must
  reference existing ids, acyclic, conditional branch targets must declare
  `depends_on: [conditional_id]`).
- **Few-shot:** two examples (http→delay chain; http→conditional branching) rendered as
  text into the system prompt rather than simulated assistant tool-call turns — OpenAI-style
  chat APIs expect every `tool_calls` message to be followed by a matching `tool`-role
  response per call id, which hypothetical examples don't have. Text examples sidestep that
  turn-pairing requirement at no real cost to few-shot effectiveness.
- **Output contract:** OpenAI-style function calling
  (`tools=[{"type": "function", "function": {...}}]`, `tool_choice` forced to `emit_dag`) so
  the model returns schema-shaped JSON, never prose to parse.
- **Determinism:** `temperature=0` for structural consistency.

## Token-limit handling

- Input `description` capped at 2000 chars (422 on oversize) — the one open-ended part of
  the budget; everything else is fixed.
- System prompt + few-shots are small and constant — known, bounded cost per call.
- Repair-retry feedback is the validator's own error string, not an open-ended transcript —
  bounded by construction, not truncation logic.

## Malformed-output guards: generate → validate → repair-retry → fail clean

```mermaid
flowchart LR
    Gen["provider.generate()"] --> Val{"parse_and_validate()<br/>(branch 02, reused verbatim)"}
    Val -->|valid| Return["return draft DAG"]
    Val -->|invalid| Repair{"attempts left?"}
    Repair -->|yes| Gen
    Repair -->|no, exhausted| Fail422["422: DagGenerationExhaustedError"]
    Gen -->|provider itself fails| Fail502["502: AIProviderFailedError<br/>(not counted as a repair attempt)"]
```

The guard is **an existing invariant, not new trust**: "malformed LLM output" is defined
precisely as "fails the same checks a human-authored DAG would," and it's the identical
validator path `POST /workflows` already runs. A provider failure (timeout, rate limit,
malformed response) is deliberately *not* retried against the repair budget — retrying an
identical broken call wouldn't help, so it fails immediately as a distinct 502.

**Prompt injection:** the description is treated as inert data throughout — passed as a
plain string argument, never interpolated into anything executed. The system prompt states
this explicitly and instructs the model to still only ever call `emit_dag`, never comply
with embedded instructions. Containment is structural, not trust-based: even if a model
somehow complied with injected instructions, the output still has to pass
`parse_and_validate` — there is no path from "attacker text in the description" to anything
other than "a validated DAG or a clean failure." Tested in
`test_prompt_injection_in_description_is_passed_through_as_inert_data`.

**Output is data, never code**: the generated DAG is validated then rendered/saved; nothing
in the response is ever executed, matching the same "script steps run a sandboxed expression
evaluator, never arbitrary code" invariant the engine already holds (`docs/engine.md`).

## Scope revision: an interactive builder, not just a static preview

The originally planned UI was AI-generate → **read-only** DAG preview → Save. Mid-session,
this was expanded to an **interactive builder**: the canvas AI-generate seeds is the same
editable canvas reachable from a blank workflow. Each node has `+` (opens a step-type
picker — http/delay/script — and appends a child step) and `−` (deletes the node,
reconnecting its children to the deleted node's own parents — "skip-connect"). This is
explicitly **beyond spec section G**, taken on as an intentional addition, not a
requirement. `conditional` steps are supported by generation but not by the interactive
picker (their two branch lists plus the `depends_on` coupling don't fit "grow only via
add-child") — a generated conditional step still renders on the canvas, just isn't
buildable from scratch through `+`.

Client-side validation is deliberately **not** a full mirror of the branch-02 validator —
the server validator (via `POST /workflows`) remains the sole authority; a client-side bug
must never be able to persist an invalid DAG. This trades instant inline feedback for a
smaller, less drift-prone surface.

Frontend layer shape (`web/src/`): `lib/builder-state.ts` (a pure, dependency-free reducer —
same pattern as branch 06's `run-events.ts` — so add/delete/reconnect logic is directly
unit-tested), `lib/dag-layout.ts` (dagre layout extracted out of branch 06's `DagCanvas` so
both the read-only viewer and this builder share one implementation),
`components/BuilderStepNode.tsx` (the `+`/`−` node), `components/StepConfigSheet.tsx`
(per-type config form), `routes/WorkflowBuilderPage.tsx` (`/workflows/new`).

## Verification performed

Backend: 12 tests (`test_ai_service.py`, `test_ai_integration.py`) against a mocked
provider — valid-first-try, invalid-then-repaired, permanently-invalid, provider-error,
prompt-injection-contained, RBAC denial, oversized-input rejection. Full suite: 123 passing.

Frontend: `tsc -b` / `vite build` / `vitest run` all pass; 10 new `builder-state.test.ts`
cases (add-child, delete-leaf, delete-middle-reconnects, delete-root, delete-with-two-
children, delete-nonexistent-noop, update-config, reset).

Live-stack (`docker compose up --build`, real Postgres, no mocks): `POST /workflows` with a
builder-shaped `dag_definition` succeeded end-to-end — the Save path is contract-compatible
with the real backend. `POST /ai/generate-dag` with no `AI_API_KEY` configured returned a
clean `502`, not a crash.

**Not verified: the interactive canvas itself**, for the same reason as branch 06 — no
browser automation tool is available in this environment. The delete/reconnect *logic* is
unit-tested; whether clicking `+`, the type picker, and the config sheet actually wire up
correctly on screen was not observed. Eyeball this in a real browser before merge.
